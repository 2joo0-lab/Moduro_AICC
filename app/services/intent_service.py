"""사용자 발화 분석 서비스 (1안: 규칙 선추출 + Qwen 9B 단일 패스).

입력 가드레일을 통과한 문장을 받아 의도(intent)·감정(sentiment)·OpenAPI 슬롯(slots)·
재질문 여부(needs_followup)를 1회 호출로 추출한다.
- 의도 목록과 슬롯 기준은 `app/policies/intent_policy.json`에서 동적으로 읽는다.
- 메인 에이전트(`app/core/models.py`)와 동일한 `Settings`·`num_ctx`를 공유해 모델 재로딩 지연을 방지한다.
- 추후 2안(파인튜닝 kluebert-v2 감정 + E5 경량 분류기) 연동을 위해 `FastClassifierProtocol` 훅을 제공한다.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import TYPE_CHECKING, Optional, Protocol

import httpx

from app.schemas.intent import (
    POLICY,
    IntentAnalysisResult,
    UnifiedLLMOutput,
    WelfareSlots,
    extract_slots_rule,
    load_intent_policy,
    merge_slots,
)

if TYPE_CHECKING:
    from app.core.settings import Settings

DEFAULT_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))

LOCAL_REGION_REQUIRED_RE = re.compile(r"(?:지자체|우리\s*동네|시청|구청|군청|도청|지역별)")

# 명확한 상담원 직접 연결 요청은 LLM 호출 없이 즉시 판별할 수 있는 보조 패턴
DIRECT_HANDOFF_RE = re.compile(
    r"(?:상담원|상담사|직원|담당자|책임자|팀장|사람)(?:분)?(?:과|하고|랑|한테|에게)?\s*"
    r"(?:연결|바꿔|통화|불러|직접\s*여쭤)"
)


# 추후 2안(HF kluebert-v2 + E5 Fast-path) 연동을 위한 확장 인터페이스
class FastClassifierProtocol(Protocol):
    # 확신이 높으면 즉시 분석 결과를 반환하고, 애매하면 None을 반환해 LLM으로 위임
    def try_classify(
        self, cleaned_text: str, rule_slots: WelfareSlots
    ) -> Optional[IntentAnalysisResult]:
        ...


# intent_policy.json을 기반으로 단일 패스 분석 시스템 프롬프트를 동적 생성
def build_unified_system_prompt(policy: dict = POLICY) -> str:
    lines = [
        "당신은 전 국민 대상 복지서비스 상담 AICC의 발화 분석기입니다.",
        "사용자 발화를 분석해 ① 의도(intent), ② 감정(sentiment), ③ 검색 슬롯(slots), ④ 재질문 필요 여부(needs_followup)를 JSON으로 반환하세요.",
        "",
        "[1. 의도(intent) 목록]",
    ]
    for key, info in policy["intents"].items():
        lines.append(f"- {key}: {info['description']}")

    lines.extend([
        "",
        "[의도 경계 기준]",
        "- 특정 복지제도명(기초연금, 청년월세 특별지원, 부모급여, 에너지바우처 등)이 명시되어 자격·금액·혜택을 물으면 welfare_detail.",
        "- 특정 제도명 없이 본인 조건·상황(나이, 임신·출산, 지역, 다자녀 등)으로 받을 수 있는 복지나 지자체 지원금을 찾으면 welfare_recommend.",
        "- 신청 방법·구비서류·신청기간·접수처·대리신청·문의처가 핵심 질문이면 application_guide.",
        "- 자살·자해·폭력·학대·응급 안전 위험은 최우선으로 crisis_emergency.",
        "- 상담원/직원 연결 요청 또는 챗봇 거부·강한 민원은 counselor_handoff.",
        "- 복지서비스와 무관한 일반 질문(날씨·주식·코딩·맛집·택배 등)은 out_of_scope.",
        "",
        "[2. 감정(sentiment) 기준]",
        "- positive: 감사·만족·칭찬 / neutral: 일반 질문·차분한 설명 / frustrated: 답답함·짜증·불만 / angry: 강한 분노·욕설·강한 민원",
        "",
        "[3. 슬롯(slots) 추출 — 발화에 없는 정보는 추측하지 말고 null 또는 []]",
        f"- life_cycle: {', '.join(policy['slot_catalog']['life_cycle'])} 중 1개",
        f"- household_type: {', '.join(policy['slot_catalog']['household_type'])} 중 해당 항목",
        f"- interest_theme: {', '.join(policy['slot_catalog']['interest_theme'])} 중 해당 항목",
        "- region_sido(시/도 정규명), region_sigungu(시/군/구명), age(정수), service_name(특정 제도명), query_keywords(1~4개)",
        "",
        "[4. 재질문(needs_followup) 기준 — 검색이 불가능한 아래 3가지 경우에만 true]",
        "- 조건(생애주기/나이·지역·가구상황·관심주제·제도명)이 하나도 없는 막연한 질문('받을 수 있는 복지 뭐 있어?')이면 true.",
        "- 지자체·우리 동네·시청 지원금을 묻는데 지역(시/도 또는 시/군/구)이 없으면 true.",
        "- 특정 제도의 기준·금액·서류를 묻는데 대상 제도명이 전혀 없으면 true (단, 일반적인 복지로·대리신청 절차 질문은 false).",
        "- 반대로 '청년정책 뭐 있나요?', '서울 주거 복지 알려줘', '장애인 일자리 추천해줘'처럼 생애주기·가구상황·관심주제·제도명 중 하나라도 명확하면 반드시 false.",
        "- needs_followup=true일 때만 followup_question에 부족한 1~2개 정보만 친절하게 묻는 짧은 1문장 작성 (false면 null).",
        "반드시 지정된 JSON 스키마로만 답하세요.",
    ])
    return "\n".join(lines)


# 규칙 슬롯 선추출 + Ollama(Qwen 9B) 단일 패스 발화 분석기
class IntentService:
    def __init__(
        self,
        settings: Optional[Settings] = None,
        *,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        num_ctx: Optional[int] = None,
        policy: Optional[dict] = None,
        fast_classifier: Optional[FastClassifierProtocol] = None,
        timeout_sec: Optional[float] = None,
    ) -> None:
        self.model = model or (settings.llm_model if settings else os.getenv("LLM_MODEL", "qwen3.5:9b-q4_K_M"))
        raw_url = base_url or (
            settings.ollama_base_url if settings else os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        )
        self.base_url = raw_url.rstrip("/")
        # app/core/models.py의 make_model()과 num_ctx를 통일해 Ollama KV-Cache 재로딩 지연을 방지
        self.num_ctx = num_ctx or DEFAULT_NUM_CTX
        self.timeout_sec = timeout_sec or (settings.llm_timeout_seconds if settings else 30.0)
        self.policy = policy or load_intent_policy()
        self.fast_classifier = fast_classifier
        self.enable_fast_classifier = os.getenv("ENABLE_FAST_CLASSIFIER", "false").lower() == "true"
        self.system_prompt = build_unified_system_prompt(self.policy)
        self.json_schema = UnifiedLLMOutput.model_json_schema()

    # 멀티턴 누적 조건이 있으면 프롬프트에 함께 전달해 중복 재질문 방지
    def _build_user_payload(
        self, cleaned_text: str, prev_slots: Optional[WelfareSlots], rule_slots: WelfareSlots
    ) -> str:
        known = merge_slots(prev_slots, rule_slots)
        compact = {k: v for k, v in known.model_dump().items() if v not in (None, [])}
        if not compact:
            return cleaned_text
        return (
            f"[현재까지 확인된 조건]\n{json.dumps(compact, ensure_ascii=False)}\n\n"
            f"[사용자 발화]\n{cleaned_text}"
        )

    def _build_request_body(self, user_content: str) -> dict:
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_content},
            ],
            "format": self.json_schema,
            "stream": False,
            "options": {"temperature": 0.0, "num_predict": 384, "num_ctx": self.num_ctx},
        }
        if self.model.startswith("qwen"):
            body["think"] = False
        return body

    # 2안 경량 분류기(활성화 시) 또는 명확한 이관 규칙으로 즉시 처리 가능한지 확인
    def _try_fast_path(
        self, cleaned_text: str, prev_slots: Optional[WelfareSlots], rule_slots: WelfareSlots, t0: float
    ) -> Optional[IntentAnalysisResult]:
        if self.enable_fast_classifier and self.fast_classifier is not None:
            fast = self.fast_classifier.try_classify(cleaned_text, merge_slots(prev_slots, rule_slots))
            if fast is not None:
                return fast

        # 짧은 명시적 상담원 연결 요청은 LLM 호출 없이 즉시 분기 (비검색 의도이므로 이전 슬롯 초기화)
        if len(cleaned_text) <= 25 and DIRECT_HANDOFF_RE.search(cleaned_text):
            return IntentAnalysisResult(
                cleaned_text=cleaned_text,
                intent="counselor_handoff",
                sentiment="neutral",
                slots=WelfareSlots(),
                needs_followup=False,
                analysis_source="rule_fast",
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            )
        return None

    # 재질문 루프를 막기 위해 검색에 충분한 최소 조건이 채워졌는지 판별
    def _has_enough_slots(self, intent: str, slots: WelfareSlots, cleaned_text: str) -> bool:
        has_region = bool(slots.region_sido or slots.region_sigungu)
        # 지자체·우리 동네 질문인데 지역이 아직 없으면 재질문을 유지
        if LOCAL_REGION_REQUIRED_RE.search(cleaned_text) and not has_region:
            return False
        if slots.service_name:
            return True
        if intent == "welfare_recommend":
            # 생애주기·가구상황·관심주제 중 하나라도 있거나 지역 포함 2축 이상이면 바로 안내 가능
            return bool(
                slots.life_cycle
                or slots.age is not None
                or slots.household_type
                or slots.interest_theme
            )
        return False

    def _finalize_result(
        self,
        cleaned_text: str,
        raw_content: str,
        prev_slots: Optional[WelfareSlots],
        rule_slots: WelfareSlots,
        t0: float,
    ) -> IntentAnalysisResult:
        parsed = UnifiedLLMOutput.model_validate_json(raw_content)

        # 비검색 의도(인사·범위밖·이관·위기)는 이전 턴 복지 슬롯을 이어받지 않는다
        if parsed.intent in ("counselor_handoff", "crisis_emergency", "chitchat", "out_of_scope"):
            final_slots = WelfareSlots()
        else:
            final_slots = merge_slots(prev_slots, parsed.slots, rule_slots)

        needs_followup = parsed.needs_followup
        missing_slots = parsed.missing_slots
        followup_question = parsed.followup_question if needs_followup else None

        # 이미 검색 가능한 최소 조건이 채워졌으면 불필요한 재질문을 해제
        if needs_followup and self._has_enough_slots(parsed.intent, final_slots, cleaned_text):
            needs_followup = False
            missing_slots = []
            followup_question = None

        return IntentAnalysisResult(
            cleaned_text=cleaned_text,
            intent=parsed.intent,
            sentiment=parsed.sentiment,
            slots=final_slots,
            needs_followup=needs_followup,
            missing_slots=missing_slots,
            followup_question=followup_question,
            analysis_source="qwen_unified",
            latency_ms=round((time.perf_counter() - t0) * 1000, 1),
        )

    # 동기 방식 발화 분석 (단위 테스트·배치 평가용)
    def analyze(
        self, cleaned_text: str, *, prev_slots: Optional[WelfareSlots] = None
    ) -> IntentAnalysisResult:
        t0 = time.perf_counter()
        rule_slots = extract_slots_rule(cleaned_text)

        fast = self._try_fast_path(cleaned_text, prev_slots, rule_slots, t0)
        if fast is not None:
            return fast

        payload = self._build_user_payload(cleaned_text, prev_slots, rule_slots)
        body = self._build_request_body(payload)
        with httpx.Client(timeout=self.timeout_sec) as client:
            resp = client.post(f"{self.base_url}/api/chat", json=body)
            resp.raise_for_status()
            raw = resp.json()["message"]["content"]
        return self._finalize_result(cleaned_text, raw, prev_slots, rule_slots, t0)

    # 비동기 방식 발화 분석 (FastAPI SSE 스트리밍 엔드포인트용)
    async def aanalyze(
        self, cleaned_text: str, *, prev_slots: Optional[WelfareSlots] = None
    ) -> IntentAnalysisResult:
        t0 = time.perf_counter()
        rule_slots = extract_slots_rule(cleaned_text)

        fast = self._try_fast_path(cleaned_text, prev_slots, rule_slots, t0)
        if fast is not None:
            return fast

        payload = self._build_user_payload(cleaned_text, prev_slots, rule_slots)
        body = self._build_request_body(payload)
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            resp = await client.post(f"{self.base_url}/api/chat", json=body)
            resp.raise_for_status()
            raw = resp.json()["message"]["content"]
        return self._finalize_result(cleaned_text, raw, prev_slots, rule_slots, t0)
