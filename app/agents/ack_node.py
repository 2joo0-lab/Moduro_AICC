"""P6 조건부 선응답 노드 (`ack_node`).

- v2.3 P6: P4/P5 통과 이후 정상 비분노 RAG 검색 턴에서만 짧은 확인 멘트(`event: ack`)를 먼저 송출한다.
- 선응답 문구는 대화 이력(`history`)에는 포함하지 않으며, `CallState.last_filler_id`에만 기록한다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langchain.messages import AIMessage, HumanMessage
from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from app.agents.state import CounselState, TurnContext

if TYPE_CHECKING:
    from app.services.ack_agent import AckAgent


def make_ack_node(ack_agent: AckAgent | None):
    async def ack_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        if ack_agent is None:
            return {"ack_text": None}

        ctx = runtime.context
        decision = state["decision"]
        assert decision is not None

        ack_history = [
            HumanMessage(content) if role == "user" else AIMessage(content)
            for role, content in ctx.history[-2:]
        ]
        ack_result = await ack_agent.respond(decision.analysis.cleaned_text, ack_history)
        if ctx.call_state is not None:
            ctx.call_state.last_filler_id = f"ack:{ack_result.kind}"

        writer = get_stream_writer()
        writer({"type": "ack", "text": ack_result.text, "kind": ack_result.kind})
        return {"ack_text": ack_result.text}

    return ack_node
