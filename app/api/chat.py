"""Ollama 채팅 응답을 SSE로 제공한다."""

import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated, TYPE_CHECKING, cast

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints

from app.services.chat import stream_chat
from app.services.errors import ServiceError, log_request_error

if TYPE_CHECKING:
    from app.core.runtime import Runtime


router = APIRouter()


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def sse_event(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post(
    '/chat',
    response_class=StreamingResponse,
    responses={200: {'content': {'text/event-stream': {'schema': {'type': 'string'}}}}},
)
async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
    runtime = cast('Runtime', request.app.get_runtime())
    model = runtime.model_factory()

    async def events() -> AsyncIterator[str]:
        try:
            async with aclosing(stream_chat(model, body.message)) as chunks:
                async for text in chunks:
                    yield sse_event('delta', {'text': text})
        except ServiceError as error:
            log_request_error(request, error, error.http_status)
            yield sse_event('error', error.envelope())
            return
        yield sse_event('done', {})

    return StreamingResponse(
        events(),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )
