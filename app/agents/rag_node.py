"""P7 복지 지식 근거 검색 노드 (`rag_node`).

- 현재 `main`의 PostgreSQL `WelfareService`를 호출해 관련 중앙·지자체 복지서비스를 조회한다.
- 향후 팀 하이브리드/벡터 RAG로 고도화할 때 이 파일만 교체하면 그래프 전체와 무충돌로 통합된다.
"""

from __future__ import annotations

import logging
from typing import Any

from langgraph.runtime import Runtime

from app.agents.state import CounselState, TurnContext

logger = logging.getLogger("uvicorn.error")


def make_rag_node(rag_service: Any):
    async def rag_node(state: CounselState, runtime: Runtime[TurnContext]) -> dict[str, Any]:
        ctx = runtime.context
        decision = state["decision"]
        assert decision is not None

        db_hits: list[dict[str, Any]] = []
        allowed_source_ids: set[str] | None = None

        if rag_service is not None and hasattr(rag_service, "search_welfare"):
            try:
                db_hits = rag_service.search_welfare(
                    decision.analysis.slots,
                    query=decision.analysis.standalone_query or decision.analysis.cleaned_text,
                    limit=3,
                )
                if db_hits:
                    allowed_source_ids = {h["serv_id"] for h in db_hits if h.get("serv_id")}
                    logger.info(
                        "PostgreSQL 복지 조회 완료 request_id=%s hits=%s",
                        ctx.request_id,
                        [f"{h['serv_id']}:{h['serv_nm']}" for h in db_hits],
                    )
            except Exception as exc:
                logger.warning("PostgreSQL 복지 조회 생략(폴백) error=%s", type(exc).__name__)

        return {
            "db_hits": db_hits,
            "allowed_source_ids": allowed_source_ids,
        }

    return rag_node
