"""입·모델·출력 가드레일 패키지 진입점.

실제 구현은 역할별로 아래 3개 모듈에 분리되어 있다.
- `app/guardrails/input_guard.py` : 입력 정규화·보안·위기·PII 마스킹 (`@before_agent`)
- `app/guardrails/model_guard.py` : RAG/도구 결과 간접 인젝션 정제 (`@before_model`)
- `app/guardrails/output_guard.py`: 최종 응답 검사·정제·PII 재노출 차단 (`@after_agent`)
"""

from app.guardrails.input_guard import (
    GuardrailError,
    check_content,
    check_text,
    content_guardrail,
    mask_pii,
    normalize_and_mask,
)
from app.guardrails.model_guard import MAX_CONVERSATION_MESSAGES, model_input_guardrail
from app.guardrails.output_guard import (
    ELIGIBILITY_DISCLAIMER,
    HAN_CHARACTER,
    OutputCheckResult,
    check_stream_chunk,
    output_guardrail,
    validate_and_sanitize_output,
)

# 에이전트에 기본 등록하는 입·모델·출력 가드레일 미들웨어 묶음
DEFAULT_MIDDLEWARES = [content_guardrail, model_input_guardrail, output_guardrail]

__all__ = [
    "GuardrailError",
    "HAN_CHARACTER",
    "ELIGIBILITY_DISCLAIMER",
    "MAX_CONVERSATION_MESSAGES",
    "DEFAULT_MIDDLEWARES",
    "OutputCheckResult",
    "mask_pii",
    "normalize_and_mask",
    "check_content",
    "check_text",
    "content_guardrail",
    "model_input_guardrail",
    "output_guardrail",
    "check_stream_chunk",
    "validate_and_sanitize_output",
]
