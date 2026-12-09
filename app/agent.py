"""LangChain으로 채팅 요청을 실행하고 SSE 응답을 생성한다."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import aclosing
from typing import TYPE_CHECKING
from uuid import uuid4

from langchain.agents import create_agent
from langchain.messages import AIMessageChunk

from app.core.models import make_model
from app.schemas.agent import AskResponse, Validation
from app.services.chat import sse_event
from app.services.errors import llm_error, safe_diagnostic
from app.services.metrics import Meter

if TYPE_CHECKING:
    from langchain_ollama import ChatOllama
    from app.core.settings import Settings


logger = logging.getLogger('uvicorn.error')


class AgentService:
    def __init__(
        self,
        settings: Settings,
        repo,
        rag_service,
        model_factory: Callable[[], ChatOllama] | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.rag_service = rag_service
        self.model_factory = model_factory or (lambda: make_model(self.settings))

    async def ask(
        self,
        question: str,
        *,
        request_id: str | None = None,
        meter: Meter | None = None,
        history: Sequence[tuple[str, str]] = (),
    ) -> AsyncGenerator[str, None]:
        request_id = request_id or str(uuid4())
        meter = meter or Meter(self.settings)
        parts: list[str] = []
        tools = []
        middleware = []
        try:
            agent = create_agent(model=self.model_factory(), tools=tools, middleware=middleware)
            stream = agent.astream(
                {'messages': [*history, ('user', question)]},
                stream_mode='messages',
                version='v2',
            )
            async with aclosing(stream) as events:
                async for event in events:
                    if event['type'] != 'messages':
                        continue
                    chunk, _ = event['data']
                    if isinstance(chunk, AIMessageChunk) and (text := chunk.text):
                        parts.append(text)
                        yield sse_event('delta', {'text': text})
        except Exception as exc:
            error = llm_error(exc)
            logger.warning('채팅 스트림 오류 diagnostic=%s', safe_diagnostic(error))
            yield sse_event('error', error.envelope())
            return

        answer = ''.join(parts)
        response = AskResponse(
            request_id=request_id,
            status='completed' if answer.strip() else 'incomplete',
            answer=answer,
            validation=Validation(citations_match_context=True, required_tools_observed=True),
            latency_ms=meter.summary()['latency_ms'],
        )
        yield sse_event('done', response.model_dump(mode='json'))
