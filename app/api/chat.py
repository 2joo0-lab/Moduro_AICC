"""Ollama 채팅 응답을 SSE로 제공한다."""
from uuid import uuid4
from typing import  TYPE_CHECKING

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.services.metrics import Meter
from app.schemas.chat import ChatAskRequest

if TYPE_CHECKING:
    from app.core.runtime import Runtime


router = APIRouter()


@router.post(
    '/chat',
    response_class=StreamingResponse,
    responses={200: {'content': {'text/event-stream': {'schema': {'type': 'string'}}}}},
)
async def chat(body: ChatAskRequest, request: Request) -> StreamingResponse:
    runtime: Runtime = request.app.state.get_runtime()
    runtime.health()
    request_id = str(uuid4())
    meter = Meter(runtime.settings)
    return StreamingResponse(
        runtime.agent.ask(question=body.message, request_id=request_id, meter=meter),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
    )
