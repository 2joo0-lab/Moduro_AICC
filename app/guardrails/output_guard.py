"""출력 검사 및 정제 가드레일 모듈 (`@after_agent` + 독립 정제 함수).

LLM이 생성한 답변이 사용자에게 전달되기 전에 아래 항목을 검사·정제한다.
1. 내부 추론 태그(`<think>...</think>`) 및 제어문자 제거
2. 내부 시스템 프롬프트·스택트레이스·오류 원문 유출 차단
3. 한자(漢字) 혼입 차단 및 개인정보(PII)·비밀키 재노출 마스킹
4. 확정 지급 단정 표현 완화(심사 안내 문구 보완) 및 공백·과도한 길이 정리
5. (확장 훅) RAG 출처 ID 검증 — 추후 백엔드 RAG 연동 시 근거 없는 출처 제거
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from langchain.agents.middleware import AgentState, after_agent
from langchain.messages import AIMessage
from langgraph.runtime import Runtime

from app.guardrails.input_guard import CONTROL_CHAR, GuardrailError, mask_pii

# 외부 패키지 의존성을 늘리지 않기 위해 표준 re로 CJK 한자 유니코드 범위 감지
HAN_CHARACTER = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")

# 내부 추론 태그 및 시스템/예외 유출 감지 패턴
THINK_BLOCK = re.compile(r"<think\b[^>]*>.*?</think>", re.I | re.S)
INTERNAL_LEAK = re.compile(
    r"(?:</?(?:persona|language|scope|security|instructions|response)\b[^>]*>|"
    r"Traceback \(most recent call last\):|"
    r"psycopg2?\.|sqlalchemy\.exc\.|File \"[^\"]+\.py\", line \d+)",
    re.I,
)

# 복지 상담 과장·확정 단정 표현 및 미검증 금액·비율 표현 감지
GUARANTEE_CLAIM = re.compile(
    r"(?:100%\s*(?:지급|선정|확정)|무조건\s*(?:받으실|지급|선정)|반드시\s*(?:지급됩니다|선정됩니다|받으실\s*수\s*있))"
)
UNVERIFIED_FIGURE_CLAIM = re.compile(
    r"(?:\d[\d,\.]*\s*(?:만\s*원|억\s*원)|중위소득\s*\d+\s*%|최저임금(?:의)?\s*\d+\s*%)"
)
AWKWARD_HONORIFIC = (
    (re.compile(r"친구님"), "고객님"),
    (re.compile(r"어르신님"), "어르신"),
)
ELIGIBILITY_DISCLAIMER = (
    "※ 실제 지원 여부와 금액·선정 기준은 변동될 수 있으므로 복지로 또는 관할 주민센터(129) 심사를 통해 최종 확인해 주세요."
)

# 출처 표기 패턴 (예: [출처: WLF00001234] 또는 [SERV-123])
SOURCE_TAG = re.compile(r"\[(?:출처\s*:\s*)?([A-Z]{2,6}-?\d{3,12})\]")

MAX_OUTPUT_CHARS = 2500
FALLBACK_HAN_MSG = "죄송합니다. 이해하기 쉬운 우리말로 다시 안내해 드릴게요. 한 번 더 말씀해 주시겠어요?"
FALLBACK_LEAK_MSG = "죄송합니다. 안내 문구를 정리하는 중 문제가 발생했습니다. 궁금하신 복지 내용을 다시 말씀해 주세요."
FALLBACK_EMPTY_MSG = "죄송합니다. 답변을 생성하지 못했습니다. 질문을 조금만 더 자세히 말씀해 주시겠어요?"


# 출력 검사·정제 결과 컨테이너
@dataclass
class OutputCheckResult:
    text: str
    modified: bool = False
    warnings: list[str] = field(default_factory=list)


# 스트리밍 중 개별 청크의 즉시 차단 사유(한자·내부 태그) 확인 (정상이면 None)
def check_stream_chunk(chunk_text: str) -> str | None:
    if not chunk_text:
        return None
    if HAN_CHARACTER.search(chunk_text):
        return "han_character"
    if INTERNAL_LEAK.search(chunk_text):
        return "internal_leak"
    return None


# 최종 응답 텍스트 검사·정제 (에이전트 미들웨어와 SSE 응답 계층 공용)
def validate_and_sanitize_output(
    text: str,
    *,
    allowed_source_ids: set[str] | None = None,
    raise_on_han: bool = True,
) -> OutputCheckResult:
    if not isinstance(text, str) or not text.strip():
        return OutputCheckResult(text=FALLBACK_EMPTY_MSG, modified=True, warnings=["empty_output"])

    original = text
    warnings: list[str] = []

    # 1. 내부 추론 태그(<think>) 및 제어문자 제거
    cleaned = THINK_BLOCK.sub("", text)
    if cleaned != text:
        warnings.append("stripped_think_block")
    cleaned = CONTROL_CHAR.sub("", cleaned)

    # 2. 시스템 프롬프트·예외 스택트레이스 유출 차단
    if INTERNAL_LEAK.search(cleaned):
        raise GuardrailError(FALLBACK_LEAK_MSG)

    # 3. 한자 혼입 차단
    if HAN_CHARACTER.search(cleaned):
        if raise_on_han:
            raise GuardrailError(FALLBACK_HAN_MSG)
        warnings.append("han_character_detected")

    # 4. 개인정보(PII) 및 비밀키 재노출 마스킹
    masked = mask_pii(cleaned)
    if masked != cleaned:
        warnings.append("masked_pii_in_output")
        cleaned = masked

    # 5. 출처 ID 검증 훅 (RAG 계층에서 허용 ID 목록을 넘긴 경우 미확인 출처 제거)
    if allowed_source_ids is not None:
        cited = set(SOURCE_TAG.findall(cleaned))
        unverified = cited - allowed_source_ids
        if unverified:
            warnings.append(f"removed_unverified_sources:{sorted(unverified)}")
            cleaned = SOURCE_TAG.sub(
                lambda m: m.group(0) if m.group(1) in allowed_source_ids else "",
                cleaned,
            )

    # 6. 어색한 호칭 보정 및 공백·줄바꿈·과도한 길이 정리
    for pattern, repl in AWKWARD_HONORIFIC:
        replaced = pattern.sub(repl, cleaned)
        if replaced != cleaned:
            warnings.append("normalized_honorific")
            cleaned = replaced

    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return OutputCheckResult(text=FALLBACK_EMPTY_MSG, modified=True, warnings=warnings + ["empty_after_clean"])
    if len(cleaned) > MAX_OUTPUT_CHARS:
        cleaned = cleaned[:MAX_OUTPUT_CHARS].rstrip() + "\n\n(내용이 길어 핵심만 안내해 드렸습니다. 더 궁금한 항목을 말씀해 주세요.)"
        warnings.append("truncated_output")

    # 7. 확정 지급 단정 표현 또는 미검증 금액·비율 수치 포함 시 최신 기준 확인 안내 보완
    has_disclaimer = any(k in cleaned for k in ("최종 확인", "최종 결정", "변동될 수"))
    needs_disclaimer = bool(GUARANTEE_CLAIM.search(cleaned)) or (
        allowed_source_ids is None and bool(UNVERIFIED_FIGURE_CLAIM.search(cleaned))
    )
    if needs_disclaimer and not has_disclaimer:
        cleaned = f"{cleaned}\n\n{ELIGIBILITY_DISCLAIMER}"
        warnings.append("appended_eligibility_disclaimer")

    return OutputCheckResult(text=cleaned, modified=(cleaned != original), warnings=warnings)


# LangChain 에이전트 최종 응답 직전(1회) 출력 검사·정제 적용
@after_agent
def output_guardrail(state: AgentState, runtime: Runtime) -> dict | None:
    reply = state["messages"][-1]
    if not isinstance(reply, AIMessage):
        return None
    result = validate_and_sanitize_output(reply.text, raise_on_han=True)
    if result.modified:
        return {"messages": [reply.model_copy(update={"content": result.text})]}
    return None
