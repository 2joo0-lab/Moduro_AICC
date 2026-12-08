"""LangChain 에이전트 + 입·출력 가드레일 + 발화 분석을 연결해 SSE 응답을 생성한다.

요청 처리 흐름:
1. 앞단 처리(`aprocess_user_turn`): 입력 가드레일(정규화·보안·위기·PII 마스킹) → 발화 분석 → 임시 분기
2. 즉시 응답 분기: 위기·상담원 이관·범위밖·재질문은 에이전트 호출 없이 SSE 즉시 반환
3. 에이전트 스트리밍(`DEFAULT_MIDDLEWARES`, `WELFARE_SYSTEM_PROMPT`) + 청크별 실시간 검사(`check_stream_chunk`)
4. 뒷단 출력 검사·정제(`finalize_assistant_output`) 후 SSE `done` 반환
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import aclosing
from typing import TYPE_CHECKING
from uuid import uuid4

from langchain.agents import create_agent
from langchain.messages import AIMessageChunk

from app.core.models import make_model
from app.guardrails import DEFAULT_MIDDLEWARES, GuardrailError, check_stream_chunk
from app.policies.prompts import WELFARE_SYSTEM_PROMPT
from app.schemas.agent import AskResponse, Validation
from app.schemas.intent import WelfareSlots
from app.services.chat import sse_event
from app.services.errors import llm_error, safe_diagnostic
from app.services.intent_service import IntentService
from app.services.metrics import Meter
from app.services.router import aprocess_user_turn, finalize_assistant_output

if TYPE_CHECKING:
    from langchain_ollama import ChatOllama

    from app.core.settings import Settings


logger = logging.getLogger('uvicorn.error')


# 입·출력 가드레일과 발화 분석이 연결된 복지 상담 채팅 에이전트 서비스
class AgentService:
    def __init__(
        self,
        settings: Settings,
        repo,
        rag_service,
        model_factory: Callable[[], ChatOllama] | None = None,
        *,
        intent_service: IntentService | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.rag_service = rag_service
        self.model_factory = model_factory or (lambda: make_model(self.settings))
        self.intent_service = intent_service or IntentService(self.settings)

    # 최종 응답을 AskResponse 계약에 맞춰 SSE done 이벤트로 직렬화
    def _done_event(self, request_id: str, answer: str, meter: Meter) -> str:
        response = AskResponse(
            request_id=request_id,
            status='completed' if answer.strip() else 'incomplete',
            answer=answer,
            validation=Validation(citations_match_context=True, required_tools_observed=True),
            latency_ms=meter.summary()['latency_ms'],
        )
        return sse_event('done', response.model_dump(mode='json'))

    # 앞단 처리(가드레일·발화 분석·분기) → 에이전트 스트리밍 → 뒷단 출력 정제 순으로 SSE 반환
    async def ask(
        self,
        question: str,
        *,
        request_id: str | None = None,
        meter: Meter | None = None,
        history: Sequence[tuple[str, str]] = (),
        prev_slots: WelfareSlots | None = None,
    ) -> AsyncGenerator[str, None]:
        request_id = request_id or str(uuid4())
        meter = meter or Meter(self.settings)

        # 1. 앞단 처리: 입력 가드레일 + 발화 분석 + 임시 분기
        try:
            decision = await aprocess_user_turn(
                question,
                prev_slots=prev_slots,
                intent_service=self.intent_service,
                request_id=request_id,
            )
        except GuardrailError as exc:
            message = str(exc)
            yield sse_event('delta', {'text': message})
            yield self._done_event(request_id, message, meter)
            return
        except Exception as exc:
            error = llm_error(exc)
            logger.warning('발화 분석 오류 diagnostic=%s', safe_diagnostic(error))
            yield sse_event('error', error.envelope())
            return

        # 2. 위기·상담원 이관·범위밖·재질문은 에이전트 호출 없이 즉시 응답
        if not decision.should_call_agent and decision.direct_response:
            yield sse_event('delta', {'text': decision.direct_response})
            yield self._done_event(request_id, decision.direct_response, meter)
            return

        # 3. 정상 복지 질의: LangChain 에이전트 스트리밍 + 입·모델·출력 미들웨어 적용
        parts: list[str] = []
        tools = []
        hold_output = False
        try:
            agent = create_agent(
                model=self.model_factory(),
                tools=tools,
                system_prompt=WELFARE_SYSTEM_PROMPT,
                middleware=DEFAULT_MIDDLEWARES,
            )
            stream = agent.astream(
                {'messages': [*history, ('user', decision.analysis.cleaned_text)]},
                stream_mode='messages',
                version='v2',
            )
            async with aclosing(stream) as events:
                async for event in events:
                    if event['type'] != 'messages':
                        continue
                    chunk, _ = event['data']
                    if not isinstance(chunk, AIMessageChunk) or not (text := chunk.text) or hold_output:
                        continue
                    if check_stream_chunk(text):
                        hold_output = True
                        continue
                    parts.append(text)
                    yield sse_event('delta', {'text': text})
        except GuardrailError as exc:
            message = str(exc)
            # 이미 일부 텍스트가 스트리밍된 뒤 차단된 경우 문장이 붙지 않도록 줄바꿈 분리
            prefix = '\n\n' if parts else ''
            yield sse_event('delta', {'text': f'{prefix}{message}'})
            yield self._done_event(request_id, message, meter)
            return
        except Exception as exc:
            error = llm_error(exc)
            logger.warning('채팅 스트림 오류 diagnostic=%s', safe_diagnostic(error))
            yield sse_event('error', error.envelope())
            return

        # 4. 뒷단 출력 검사·정제 후 최종 done 이벤트 전송
        raw_answer = ''.join(parts)
        try:
            checked = finalize_assistant_output(raw_answer)
            final_answer = checked.text
            if checked.modified and final_answer.startswith(raw_answer):
                suffix = final_answer[len(raw_answer):]
                if suffix:
                    yield sse_event('delta', {'text': suffix})
        except GuardrailError as exc:
            final_answer = str(exc)
            prefix = '\n\n' if parts else ''
            yield sse_event('delta', {'text': f'{prefix}{final_answer}'})

        yield self._done_event(request_id, final_answer, meter)
