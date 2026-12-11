"""P4 발화 분석 노드 (`intent_node`).

- 2층 인텐트(정보 5 + 제어 5 + 기타 3), 감정, 문맥 위기(crisis_flag/crisis_rule), 구어체·STT 오타 보정 슬롯을 추출한다.
- 명확한 제어 인텐트(`ctrl.*`)는 패스트패스로 LLM 없이 즉시 판별한다.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from app.agents.state import CounselState, TurnContext
from app.services.intent_service import IntentService


def make_intent_node(intent_service: IntentService):
    async def intent_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        cleaned_text = state["cleaned_text"]
        call_state = ctx.call_state
        effective_prev = ctx.prev_slots or (call_state.slots if call_state is not None else None)
        slot_states = call_state.slot_states if call_state is not None else None
        clarify_count = call_state.clarify_count if call_state is not None else 0

        analysis = await intent_service.aanalyze(
            cleaned_text,
            prev_slots=effective_prev,
            slot_states=slot_states,
            clarify_count=clarify_count,
        )
        return {"analysis": analysis}

    return intent_node
