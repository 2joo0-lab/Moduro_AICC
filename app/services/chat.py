"""Ollama의 채팅 응답에서 텍스트를 스트리밍한다."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import TYPE_CHECKING

from app.services.errors import ServiceError, llm_error

if TYPE_CHECKING:
    from langchain_ollama import ChatOllama


async def stream_chat(model: ChatOllama, message: str) -> AsyncGenerator[str, None]:
    try:
        async with aclosing(model.astream(message, reasoning=False)) as chunks:
            async for chunk in chunks:
                if text := chunk.text:
                    yield text
    except ServiceError:
        raise
    except Exception as exc:
        raise llm_error(exc) from None
