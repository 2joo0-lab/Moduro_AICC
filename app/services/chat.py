"""채팅 이벤트를 SSE 형식으로 직렬화한다."""
import json


def sse_event(event: str, data: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
