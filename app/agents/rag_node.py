"""P7 복지 지식 근거 검색 노드."""

from __future__ import annotations

import logging
from typing import Any

from langgraph.runtime import Runtime

from app.agents.state import CounselState, TurnContext
from app.rag.debug import record, search_stage, search_trace

logger = logging.getLogger("uvicorn.error")


def make_rag_node(rag_service: Any, *, debug: bool = False):
    async def rag_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        decision = state["decision"]
        assert decision is not None

        db_hits: list[dict[str, Any]] = []
        allowed_source_ids: set[str] | None = None

        with search_trace(ctx.request_id, enabled=debug):
            if rag_service is not None and hasattr(rag_service, "search_welfare"):
                try:
                    with search_stage("retrieval", route=decision.action, limit=3) as result:
                        db_hits = rag_service.search_welfare(
                            decision.analysis.slots,
                            query=decision.analysis.standalone_query or decision.analysis.cleaned_text,
                            limit=3,
                        )
                        if db_hits:
                            allowed_source_ids = {h["serv_id"] for h in db_hits if h.get("serv_id")}
                            if not debug:
                                logger.info(
                                    "PostgreSQL 복지 조회 완료 request_id=%s hits=%s",
                                    ctx.request_id,
                                    [f"{h['serv_id']}:{h['serv_nm']}" for h in db_hits],
                                )
                        result["hit_count"] = len(db_hits)
                        result["source_ids"] = sorted(allowed_source_ids or ())
                except Exception as exc:
                    logger.warning(
                        "PostgreSQL 복지 조회 생략(폴백) request_id=%s error=%s",
                        ctx.request_id, type(exc).__name__,
                    )
            else:
                record("retrieval", "skipped", reason="service_unavailable")

        return {
            "db_hits": db_hits,
            "allowed_source_ids": allowed_source_ids,
        }

    return rag_node
