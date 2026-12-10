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
from app.guardrails import (
    GuardrailError,
    check_stream_chunk,
    make_default_middlewares,
    mask_personal_financials,
)
from app.policies.prompts import WELFARE_SYSTEM_PROMPT
from app.schemas.agent import AskResponse, Validation
from app.schemas.call_state import CallState
from app.schemas.intent import WelfareSlots
from app.services.chat import sse_event
from app.services.errors import llm_error, safe_diagnostic
from app.services.intent_service import IntentService
from app.services.metrics import Meter
from app.services.pipeline_router import aprocess_user_turn, finalize_assistant_output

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

    # 앞단 처리(안전·가드레일·발화 분석·분기) → 에이전트 스트리밍 → 뒷단 출력 정제 순으로 SSE 반환
    async def ask(
        self,
        question: str,
        *,
        request_id: str | None = None,
        meter: Meter | None = None,
        history: Sequence[tuple[str, str]] = (),
        prev_slots: WelfareSlots | None = None,
        call_state: CallState | None = None,
    ) -> AsyncGenerator[str, None]:
        request_id = request_id or str(uuid4())
        meter = meter or Meter(self.settings)

        # 1. 앞단 처리: 안전 게이트 + 입력 가드레일 + 발화 분석 + 분기
        try:
            decision = await aprocess_user_turn(
                question,
                prev_slots=prev_slots,
                call_state=call_state,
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

        # 2. 위기·안전확인·상담원 이관·범위밖·재질문은 에이전트 호출 없이 즉시 응답
        if not decision.should_call_agent and decision.direct_response:
            reply = decision.direct_response
            yield sse_event('delta', {'text': reply})
            yield self._done_event(request_id, reply, meter)
            return

        # 3. 정상 복지 질의: PostgreSQL DB 근거 조회(가능 시) + LangChain 에이전트 스트리밍
        # TODO(Phase 2 - RAG): 정식 벡터 RAG 도구(welfare.db + 2026 PDF) 확정 시 조회 계층 교체
        parts: list[str] = []
        tools = []
        hold_output = False
        db_hits: list[dict] = []
        allowed_source_ids: set[str] | None = None
        if (
            self.rag_service is not None
            and hasattr(self.rag_service, 'search_welfare')
            and decision.action.startswith('proceed_rag_')
        ):
            try:
                db_hits = self.rag_service.search_welfare(
                    decision.analysis.slots,
                    query=decision.analysis.standalone_query or decision.analysis.cleaned_text,
                    limit=3,
                )
                if db_hits:
                    allowed_source_ids = {h['serv_id'] for h in db_hits if h.get('serv_id')}
                    logger.info(
                        'PostgreSQL 복지 조회 완료 request_id=%s hits=%s',
                        request_id,
                        [f"{h['serv_id']}:{h['serv_nm']}" for h in db_hits],
                    )
            except Exception as exc:
                logger.warning('PostgreSQL 복지 조회 생략(폴백) error=%s', type(exc).__name__)

        try:
            # P4→P8 경계(v2.1 M6 이력 보호): 개인 소득·재산 액수만 [개인소득/재산]으로 치환해 임의 계산·단정 차단
            p8_user_text = mask_personal_financials(decision.analysis.cleaned_text)
            if p8_user_text != decision.analysis.cleaned_text:
                logger.info('P4->P8 개인 소득·재산 액수 비노출 치환 request_id=%s', request_id)

            # DB/RAG 근거와 누적 맥락은 user 발화가 아닌 system 참고 영역으로 분리해
            # @before_agent 입력 가드레일이 복지 사업 설명('단전·단수', '학대 예방' 등)을 위기로 오탐하지 않게 한다
            effective_system_prompt = WELFARE_SYSTEM_PROMPT
            context_sections: list[str] = []
            if db_hits and hasattr(self.rag_service, 'format_welfare_context'):
                context_sections.append(self.rag_service.format_welfare_context(db_hits))
            if (
                decision.analysis.standalone_query
                and decision.analysis.standalone_query != decision.analysis.cleaned_text
            ):
                safe_standalone = mask_personal_financials(decision.analysis.standalone_query)
                context_sections.append(f'[상담 맥락 기준 질의: {safe_standalone}]')
            elif decision.analysis.intent == 'ctrl.repeat' and call_state and call_state.last_assistant_reply:
                context_sections.append(
                    f'[직전 안내 내용]\n{call_state.last_assistant_reply}\n'
                    '위 내용을 더 쉽고 천천히 2~3문장으로 다시 설명해 주세요.'
                )
            if decision.empathy_opening_hint:
                context_sections.append(f'[응대 톤 지시]\n{decision.empathy_opening_hint}')
            if context_sections:
                effective_system_prompt = (
                    f"{WELFARE_SYSTEM_PROMPT}\n\n<reference_context>\n"
                    f"{'\n\n'.join(context_sections)}\n</reference_context>"
                )

            agent = create_agent(
                model=self.model_factory(),
                tools=tools,
                system_prompt=effective_system_prompt,
                middleware=make_default_middlewares(self.settings.max_conversation_messages),
            )

            safe_history = [
                (role, mask_personal_financials(content) if role == 'user' else content)
                for role, content in history
            ]
            stream = agent.astream(
                {'messages': [*safe_history, ('user', p8_user_text)]},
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

        # 4. 뒷단 출력 검사·정제(음성·챗봇 통합 구어체 + DB 출처 검증) + 턴 최종 추적 로그 후 done 반환
        raw_answer = ''.join(parts)
        output_warnings: list[str] = []
        try:
            checked = finalize_assistant_output(raw_answer, allowed_source_ids=allowed_source_ids)
            final_answer = checked.text
            output_warnings = checked.warnings
            if decision.coexisting_local_hint and decision.coexisting_local_hint not in final_answer:
                if len(final_answer) + len(decision.coexisting_local_hint) + 1 <= 260:
                    final_answer = f'{final_answer} {decision.coexisting_local_hint}'
            if decision.proactive_resume_hint and decision.proactive_resume_hint not in final_answer:
                if len(final_answer) + len(decision.proactive_resume_hint) + 1 <= 270:
                    final_answer = f'{final_answer} {decision.proactive_resume_hint}'
            if decision.pii_notice and decision.pii_notice not in final_answer:
                final_answer = f'{final_answer} {decision.pii_notice}'
            if final_answer != raw_answer and final_answer.startswith(raw_answer):
                suffix = final_answer[len(raw_answer):]
                if suffix:
                    yield sse_event('delta', {'text': suffix})
        except GuardrailError as exc:
            final_answer = str(exc)
            output_warnings = ['blocked_by_output_guard']
            prefix = '\n\n' if parts else ''
            yield sse_event('delta', {'text': f'{prefix}{final_answer}'})

        if call_state is not None:
            call_state.last_assistant_reply = final_answer

        if decision.turn_trace is not None:
            decision.turn_trace['output_warnings'] = output_warnings
            decision.turn_trace['total_latency_ms'] = meter.summary()['latency_ms']
            logger.info('turn_trace_done %s', decision.turn_trace)

        yield self._done_event(request_id, final_answer, meter)
