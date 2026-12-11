"""P5 분기 결정 노드 (`router_node`).

- v2.3 4단 우선순위(문맥 위기 → 제어/분노 → Tier 2 업무 경계 → P5 되묻기/정상 답변)로 `RouteDecision`을 확정한다.
- 즉시 응답 분기(`should_call_agent=False`)는 에이전트·RAG를 거치지 않고 바로 응답 이벤트를 송출한다.
"""

from __future__ import annotations

from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from app.agents.state import CounselState, TurnContext
from app.services.intent_service import IntentService
from app.services.pipeline_router import _commit_turn_state, decide_route


def make_router_node(intent_service: IntentService):
    async def router_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        writer = get_stream_writer()
        analysis = state["analysis"]
        assert analysis is not None

        assert ctx.call_state is not None
        decision = decide_route(
            analysis,
            policy=intent_service.policy,
            call_state=ctx.call_state,
        )
        _commit_turn_state(
            ctx.call_state,
            decision,
            slots_before=state.get("slots_before") or {},
            pii_masked=bool(state.get("pii_masked")),
            pii_notice=state.get("pii_notice"),
            request_id=ctx.request_id,
        )

        if not decision.should_call_agent and decision.direct_response:
            reply = decision.direct_response
            writer({"type": "delta", "text": reply})
            writer({
                "type": "final",
                "answer": reply,
                "route": decision.route,
                "exit_code": decision.exit_code,
                "decision": decision,
            })
            return {"decision": decision, "final_answer": reply}

        return {"decision": decision}

    return router_node
