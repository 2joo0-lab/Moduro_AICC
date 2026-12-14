"""P7 복지 지식 근거 검색 노드."""

from __future__ import annotations

import logging
from typing import Any

from langgraph.runtime import Runtime
from starlette.concurrency import run_in_threadpool

from app.agents.state import CounselState, TurnContext
from app.rag.debug import record, search_stage, search_trace

logger = logging.getLogger("uvicorn.error")
NO_EVIDENCE_ANSWER = "자료에서 확인하기 어렵습니다. 보건복지상담센터 129에 문의해 주세요."
POLICY_FIELDS = (
    "serv_id", "serv_nm", "url", "source", "region", "org", "summary", "target_detail",
    "criteria", "benefit", "apply_guide", "contact", "reference_year", "retrieval", "score",
)


def make_rag_node(rag_service: Any, *, debug: bool = False):
    async def rag_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        decision = state["decision"]
        assert decision is not None
        analysis = decision.analysis

        with search_trace(ctx.request_id, enabled=debug):
            if analysis.intent == "ctrl.repeat" and ctx.call_state and ctx.call_state.last_assistant_reply:
                record("retrieval", "skipped", reason="repeat_previous_answer")
                return {"db_hits": [], "allowed_source_ids": None}

            hits = []
            failure = "no_evidence"
            if rag_service is not None and hasattr(rag_service, "search_welfare"):
                try:
                    with search_stage("retrieval", route=decision.action, limit=3) as result:
                        hits = await run_in_threadpool(
                            rag_service.search_welfare,
                            analysis.slots,
                            query=analysis.standalone_query or analysis.cleaned_text,
                            limit=3,
                        )
                        result["hit_count"] = len(hits)
                        result["methods"] = sorted({hit.get("retrieval", "ilike") for hit in hits})
                except Exception as exc:
                    failure = "retrieval_failed"
                    hits = []
                    logger.warning(
                        "복지 근거 조회 실패 request_id=%s error=%s",
                        ctx.request_id, type(exc).__name__,
                    )
            else:
                record("retrieval", "skipped", reason="service_unavailable")

            with search_stage("select_final_evidence", limit=3) as result:
                selected = [
                    hit for hit in hits
                    if hit.get("serv_id")
                    and (hit.get("retrieval") or (hit.get("score") or 0) >= 40)
                    and (hit.get("source") != "지자체" or analysis.slots.region_sigungu)
                ][:3]
                result["candidate_count"] = len(hits)
                result["source_ids"] = [hit["serv_id"] for hit in selected]
                result["policies"] = [
                    {field: hit[field] for field in POLICY_FIELDS if field in hit}
                    for hit in selected
                ]

            if selected:
                return {
                    "db_hits": selected,
                    "allowed_source_ids": {hit["serv_id"] for hit in selected},
                }

            record("retrieval_outcome", "completed", reason=failure)
            return {
                "decision": decision.model_copy(update={
                    "route": "unknown", "exit_code": "E2",
                    "coexisting_local_hint": None, "proactive_resume_hint": None,
                }),
                "db_hits": [],
                "allowed_source_ids": set(),
                "raw_answer": NO_EVIDENCE_ANSWER,
                "retrieval_failure": failure,
            }

    return rag_node
