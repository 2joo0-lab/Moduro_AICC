"""입·모델·출력 가드레일 패키지 진입점.

실제 구현은 역할별로 아래 3개 모듈에 분리되어 있다.
- `app/guardrails/input_guard.py` : 입력 정규화·보안·위기·PII 마스킹 (`@before_agent`)
- `app/guardrails/model_guard.py` : RAG/도구 결과 간접 인젝션 정제 (`@before_model`)
- `app/guardrails/output_guard.py`: 최종 응답 검사·정제·PII 재노출 차단 (`@after_agent`)
"""

from app.guardrails.input_guard import (
    GuardrailError,
    SAFETY_CHECK_MSG,
    SafetyAssessment,
    assess_safety,
    assess_tier2_rule,
    check_content,
    check_security_only,
    check_text,
    content_guardrail,
    evaluate_safety_followup,
    is_direct_agent_request,
    is_explosive_anger,
    mask_personal_financials,
    mask_pii,
    normalize_and_mask,
    normalize_and_mask_with_meta,
)
from app.guardrails.model_guard import (
    DEFAULT_MAX_CONVERSATION_MESSAGES,
    MAX_CONVERSATION_MESSAGES,
    make_model_input_guardrail,
    model_input_guardrail,
)
from app.guardrails.output_guard import (
    ELIGIBILITY_DISCLAIMER,
    HAN_CHARACTER,
    OutputCheckResult,
    check_stream_chunk,
    output_guardrail,
    validate_and_sanitize_output,
)


# Settings 기반 입·모델·출력 가드레일 미들웨어 묶음 생성
def make_default_middlewares(max_conversation_messages: int = DEFAULT_MAX_CONVERSATION_MESSAGES) -> list:
    return [content_guardrail, make_model_input_guardrail(max_conversation_messages), output_guardrail]


# 에이전트에 기본 등록하는 입·모델·출력 가드레일 미들웨어 묶음
DEFAULT_MIDDLEWARES = make_default_middlewares()

__all__ = [
    "GuardrailError",
    "SafetyAssessment",
    "HAN_CHARACTER",
    "ELIGIBILITY_DISCLAIMER",
    "DEFAULT_MAX_CONVERSATION_MESSAGES",
    "MAX_CONVERSATION_MESSAGES",
    "DEFAULT_MIDDLEWARES",
    "make_default_middlewares",
    "make_model_input_guardrail",
    "OutputCheckResult",
    "SAFETY_CHECK_MSG",
    "mask_pii",
    "mask_personal_financials",
    "normalize_and_mask",
    "normalize_and_mask_with_meta",
    "assess_safety",
    "assess_tier2_rule",
    "evaluate_safety_followup",
    "is_direct_agent_request",
    "is_explosive_anger",
    "check_security_only",
    "check_content",
    "check_text",
    "content_guardrail",
    "model_input_guardrail",
    "output_guardrail",
    "check_stream_chunk",
    "validate_and_sanitize_output",
]
