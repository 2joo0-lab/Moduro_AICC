"""임시 분기 처리기 및 앞·뒷단 통합 진입점.

주의: 이 파일의 분기 규칙은 팀 회의 전 임시 구현입니다.
분기 조건·안내 문구가 확정되면 `app/policies/intent_policy.json`과 `decide_route()`만 교체하면 되며,
입·출력 가드레일(`app/guardrails/`)과 발화 분석기(`app/services/intent_service.py`)는 그대로 유지할 수 있습니다.
"""

from __future__ import annotations

import logging
from typing import Optional

from app.guardrails.input_guard import check_text
from app.guardrails.output_guard import OutputCheckResult, validate_and_sanitize_output
from app.schemas.intent import (
    IntentAnalysisResult,
    RouteAction,
    RouteDecision,
    WelfareSlots,
    load_intent_policy,
)
from app.services.intent_service import IntentService

logger = logging.getLogger("uvicorn.error")


# [임시] 발화 분석 결과(의도·감정·재질문)를 바탕으로 다음 처리 경로 결정
def decide_route(
    analysis: IntentAnalysisResult, *, policy: Optional[dict] = None
) -> RouteDecision:
    cfg = policy or load_intent_policy()
    routing_cfg = cfg["routing_policy"]
    templates = routing_cfg["templates"]

    # 1. 긴급 위기 최우선 분기
    if analysis.intent == "crisis_emergency":
        return RouteDecision(
            action="crisis_hotline",
            should_call_agent=False,
            escalate_to_human=True,
            direct_response=templates["crisis_hotline"],
            analysis=analysis,
        )

    # 2. 상담원 연결 요청 또는 강한 분노(angry) 이관
    if analysis.intent == "counselor_handoff" or (
        routing_cfg.get("escalate_on_angry", True) and analysis.sentiment == "angry"
    ):
        return RouteDecision(
            action="escalate_human",
            should_call_agent=False,
            escalate_to_human=True,
            direct_response=templates["escalate_human"],
            analysis=analysis,
        )

    # 3. 복지 상담 범위 밖 요청 즉시 안내
    if analysis.intent == "out_of_scope":
        return RouteDecision(
            action="reject_out_of_scope",
            should_call_agent=False,
            direct_response=templates["reject_out_of_scope"],
            analysis=analysis,
        )

    # 4. 조건/제도명 누락 시 검색 생략하고 재질문 반환
    if (
        routing_cfg.get("allow_followup_short_circuit", True)
        and analysis.needs_followup
        and analysis.followup_question
    ):
        return RouteDecision(
            action="ask_followup",
            should_call_agent=False,
            direct_response=analysis.followup_question,
            analysis=analysis,
        )

    # 5. 정상 복지 질의 또는 일상 대화는 뒷단 에이전트/RAG로 전달
    action: RouteAction = cfg["intents"][analysis.intent]["default_action"]
    return RouteDecision(
        action=action,
        should_call_agent=True,
        analysis=analysis,
    )


# 앞단 전체 흐름(동기): 입력 가드레일 → 발화 분석 → 임시 분기 결정
def process_user_turn(
    user_text: str,
    *,
    prev_slots: Optional[WelfareSlots] = None,
    intent_service: Optional[IntentService] = None,
) -> RouteDecision:
    cleaned_text = check_text(user_text)
    service = intent_service or IntentService()
    analysis = service.analyze(cleaned_text, prev_slots=prev_slots)
    return decide_route(analysis, policy=service.policy)


# 앞단 전체 흐름(비동기, SSE 에이전트용): 입력 가드레일 → 발화 분석 → 임시 분기 + 요약 로그
async def aprocess_user_turn(
    user_text: str,
    *,
    prev_slots: Optional[WelfareSlots] = None,
    intent_service: Optional[IntentService] = None,
    request_id: Optional[str] = None,
) -> RouteDecision:
    cleaned_text = check_text(user_text)
    service = intent_service or IntentService()
    analysis = await service.aanalyze(cleaned_text, prev_slots=prev_slots)
    decision = decide_route(analysis, policy=service.policy)
    compact_slots = {k: v for k, v in analysis.slots.model_dump().items() if v not in (None, [])}
    logger.info(
        "발화 분석 완료 request_id=%s intent=%s sentiment=%s action=%s source=%s slots=%s ms=%.1f",
        request_id or "-",
        analysis.intent,
        analysis.sentiment,
        decision.action,
        analysis.analysis_source,
        compact_slots,
        analysis.latency_ms,
    )
    return decision


# 뒷단 출력 검사·정제 진입점: 한자·유출 차단, PII 마스킹, 단정 표현 보완, 출처 검증
def finalize_assistant_output(
    raw_output: str, *, allowed_source_ids: Optional[set[str]] = None
) -> OutputCheckResult:
    return validate_and_sanitize_output(raw_output, allowed_source_ids=allowed_source_ids)
