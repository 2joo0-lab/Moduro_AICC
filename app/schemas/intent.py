"""복지 발화 분석(의도·감정·슬롯·재질문) 및 임시 라우팅 Pydantic 스키마.

- `app/policies/intent_policy.json`을 단일 기준(Single Source of Truth)으로 읽어 사용한다.
- 공공데이터포털 15090532(중앙부처)·15108347(지자체) OpenAPI 필터와 1:1 매핑되는 슬롯을 정의한다.
- 결정적 규칙 기반 슬롯 선추출(`extract_slots_rule`)과 멀티턴 슬롯 누적 병합(`merge_slots`)을 함께 제공한다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

POLICY_PATH = Path(__file__).resolve().parent.parent / "policies" / "intent_policy.json"


# 의도·슬롯·임시 분기 정책 JSON 로드
def load_intent_policy(path: Path = POLICY_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


POLICY = load_intent_policy()
VALID_LIFE_CYCLES = tuple(POLICY["slot_catalog"]["life_cycle"])
VALID_HOUSEHOLD_TYPES = tuple(POLICY["slot_catalog"]["household_type"])
VALID_INTEREST_THEMES = tuple(POLICY["slot_catalog"]["interest_theme"])

IntentType = Literal[
    "welfare_recommend",
    "welfare_detail",
    "application_guide",
    "counselor_handoff",
    "crisis_emergency",
    "chitchat",
    "out_of_scope",
]
SentimentType = Literal["positive", "neutral", "frustrated", "angry"]
RouteAction = Literal[
    "proceed_rag_list",
    "proceed_rag_detail",
    "proceed_rag_apply",
    "ask_followup",
    "escalate_human",
    "crisis_hotline",
    "direct_reply",
    "reject_out_of_scope",
]


# 공공데이터 OpenAPI(중앙부처·지자체) 조회 필터에 매핑되는 슬롯 구조
class WelfareSlots(BaseModel):
    model_config = ConfigDict(extra="forbid")

    region_sido: Optional[str] = Field(default=None, description="시/도 정규 명칭 (예: 서울특별시)")
    region_sigungu: Optional[str] = Field(default=None, description="시/군/구명 (예: 강남구, 수원시)")
    age: Optional[int] = Field(default=None, ge=0, le=120, description="발화에 명시된 나이(정수)")
    life_cycle: Optional[str] = Field(default=None, description="생애주기 7종 중 1개")
    household_type: list[str] = Field(default_factory=list, description="가구상황 목록")
    interest_theme: list[str] = Field(default_factory=list, description="관심주제 목록")
    service_name: Optional[str] = Field(default=None, description="특정 복지제도명")
    query_keywords: list[str] = Field(default_factory=list, description="검색 핵심 키워드 1~4개")


# LLM 단일 패스(1회 호출)에서 강제하는 JSON 응답 스키마
class UnifiedLLMOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentType
    sentiment: SentimentType
    slots: WelfareSlots = Field(default_factory=WelfareSlots)
    needs_followup: bool = Field(description="검색 전 추가 질문이 필요한지 여부")
    missing_slots: list[str] = Field(default_factory=list, description="부족한 슬롯명 목록")
    followup_question: Optional[str] = Field(default=None, description="추가 질문이 필요할 때 건넬 짧은 1문장")

    @model_validator(mode="after")
    def normalize_and_validate(self) -> "UnifiedLLMOutput":
        # 비검색 의도는 재질문을 강제 해제
        if self.intent in ("counselor_handoff", "crisis_emergency", "chitchat", "out_of_scope"):
            self.needs_followup = False
            self.missing_slots = []
            self.followup_question = None

        # 카탈로그 외 표기 변형을 표준 값으로 정규화
        if self.slots.region_sido:
            self.slots.region_sido = normalize_sido(self.slots.region_sido)
        if self.slots.life_cycle and self.slots.life_cycle not in VALID_LIFE_CYCLES:
            self.slots.life_cycle = _normalize_life_cycle(self.slots.life_cycle)
        self.slots.household_type = list(
            dict.fromkeys(v for v in (_normalize_household(x) for x in self.slots.household_type) if v)
        )
        self.slots.interest_theme = list(
            dict.fromkeys(v for v in (_normalize_interest(x) for x in self.slots.interest_theme) if v)
        )
        return self


# 발화 분석 서비스(app/services/intent_service.py)가 반환하는 최종 분석 결과
class IntentAnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cleaned_text: str
    intent: IntentType
    sentiment: SentimentType
    slots: WelfareSlots = Field(default_factory=WelfareSlots)
    needs_followup: bool = False
    missing_slots: list[str] = Field(default_factory=list)
    followup_question: Optional[str] = None
    analysis_source: Literal["rule_fast", "qwen_unified", "fast_classifier"] = "qwen_unified"
    latency_ms: float = 0.0


# 임시 분기 처리기(app/services/router.py)가 반환하는 다음 행동 결정
class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: RouteAction
    should_call_agent: bool
    escalate_to_human: bool = False
    direct_response: Optional[str] = None
    analysis: IntentAnalysisResult


# 결정적 규칙 기반 슬롯 선추출용 정규화 사전 및 정규식
SIDO_MAP = {
    "서울": "서울특별시", "서울시": "서울특별시", "서울특별시": "서울특별시",
    "부산": "부산광역시", "부산시": "부산광역시", "부산광역시": "부산광역시",
    "대구": "대구광역시", "대구시": "대구광역시", "대구광역시": "대구광역시",
    "인천": "인천광역시", "인천시": "인천광역시", "인천광역시": "인천광역시",
    "광주": "광주광역시", "광주시": "광주광역시", "광주광역시": "광주광역시",
    "대전": "대전광역시", "대전시": "대전광역시", "대전광역시": "대전광역시",
    "울산": "울산광역시", "울산시": "울산광역시", "울산광역시": "울산광역시",
    "세종": "세종특별자치시", "세종시": "세종특별자치시", "세종특별자치시": "세종특별자치시",
    "경기": "경기도", "경기도": "경기도",
    "강원": "강원특별자치도", "강원도": "강원특별자치도", "강원특별자치도": "강원특별자치도",
    "충북": "충청북도", "충청북도": "충청북도",
    "충남": "충청남도", "충청남도": "충청남도",
    "전북": "전북특별자치도", "전라북도": "전북특별자치도", "전북특별자치도": "전북특별자치도",
    "전남": "전라남도", "전라남도": "전라남도",
    "경북": "경상북도", "경상북도": "경상북도",
    "경남": "경상남도", "경상남도": "경상남도",
    "제주": "제주특별자치도", "제주도": "제주특별자치도", "제주특별자치도": "제주특별자치도",
}

SIDO_RE = re.compile(
    r"(서울특별시|서울시|서울|부산광역시|부산시|부산|대구광역시|대구시|대구|"
    r"인천광역시|인천시|인천|광주광역시|광주시|광주|대전광역시|대전시|대전|"
    r"울산광역시|울산시|울산|세종특별자치시|세종시|세종|경기도|경기|"
    r"강원특별자치도|강원도|강원|충청북도|충북|충청남도|충남|"
    r"전북특별자치도|전라북도|전북|전라남도|전남|경상북도|경북|경상남도|경남|"
    r"제주특별자치도|제주도|제주)(?=\s|$|[.,!?]|[가-힣]*[시군구]|에|의|로|이요|이에요|예요|입니다|살|거주)"
)

SIGUNGU_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,4}(?:구|군)|"
    r"(?:수원|용인|성남|고양|화성|부천|남양주|안산|평택|안양|시흥|파주|김포|의정부|광명|하남|군포|오산|이천|안성|구리|포천|의왕|양주|여주|과천|"
    r"창원|김해|진주|양산|거제|통영|사천|밀양|포항|구미|경산|경주|안동|김천|영주|상주|영천|"
    r"청주|충주|제천|천안|아산|서산|당진|공주|논산|보령|전주|익산|군산|정읍|남원|김제|"
    r"순천|여수|목포|광양|나주|춘천|원주|강릉|동해|속초|삼척|태백|서귀포)시)"
)
SIGUNGU_STOPWORDS = {"가구", "인가구", "연구", "요구", "청구", "친구", "식구", "인구", "창구", "입구", "출구"}
AGE_RE = re.compile(r"(?:만\s*)?(\d{1,3})\s*(?:세|살)")

KNOWN_SERVICES = [
    "기초연금", "청년월세 특별지원", "청년월세지원", "청년도약계좌", "청년내일저축계좌",
    "생계급여", "의료급여", "주거급여", "교육급여", "기초생활수급",
    "부모급여", "아동수당", "첫만남이용권", "양육수당", "아이돌봄서비스",
    "노인맞춤돌봄서비스", "장기요양보험", "노인일자리", "치매치료관리비",
    "장애인활동지원", "장애인연금", "장애수당",
    "긴급복지지원", "에너지바우처", "문화누리카드", "국민취업지원제도",
    "실업급여", "구직급여", "국민내일배움카드",
    "한부모가족지원", "산후조리비", "출산장려금", "출산지원금",
]


# 시/도 약칭을 표준 행정구역명으로 정규화
def normalize_sido(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    cleaned = raw.strip()
    return SIDO_MAP.get(cleaned, cleaned)


def _normalize_life_cycle(raw: str) -> Optional[str]:
    r = raw.strip()
    if r in VALID_LIFE_CYCLES:
        return r
    for kw, val in [
        ("노인", "노년"), ("어르신", "노년"), ("시니어", "노년"), ("고령", "노년"),
        ("아기", "영유아"), ("신생아", "영유아"), ("유아", "영유아"),
        ("어린이", "아동"), ("초등", "아동"),
        ("중학", "청소년"), ("고등", "청소년"),
        ("임산부", "임신·출산"), ("임신", "임신·출산"), ("출산", "임신·출산"),
        ("중년", "중장년"), ("장년", "중장년"),
    ]:
        if kw in r:
            return val
    return None


def _normalize_household(raw: str) -> Optional[str]:
    r = raw.strip()
    if r in VALID_HOUSEHOLD_TYPES:
        return r
    for kw, val in [
        ("한부모", "한부모·조손"), ("조손", "한부모·조손"), ("미혼모", "한부모·조손"),
        ("다문화", "다문화·탈북민"), ("탈북", "다문화·탈북민"),
        ("독거", "1인가구"), ("혼자", "1인가구"), ("1인", "1인가구"),
        ("보훈", "보훈대상자"), ("유공자", "보훈대상자"),
        ("기초수급", "저소득"), ("차상위", "저소득"), ("저소득", "저소득"),
        ("장애", "장애인"), ("다자녀", "다자녀"),
    ]:
        if kw in r:
            return val
    return None


def _normalize_interest(raw: str) -> Optional[str]:
    r = raw.strip()
    if r in VALID_INTEREST_THEMES:
        return r
    for kw, val in [
        ("월세", "주거"), ("전세", "주거"), ("임대", "주거"), ("주거", "주거"),
        ("취업", "일자리"), ("구직", "일자리"), ("일자리", "일자리"),
        ("병원", "신체건강"), ("의료", "신체건강"), ("임플란트", "신체건강"), ("틀니", "신체건강"),
        ("우울", "정신건강"), ("심리", "정신건강"),
        ("보육", "보육·교육"), ("교육", "보육·교육"), ("어린이집", "보육·교육"), ("장학", "보육·교육"),
        ("생활", "생활지원"), ("생계", "생활지원"), ("에너지", "생활지원"), ("난방", "생활지원"),
        ("금융", "서민금융"), ("대출", "서민금융"), ("저축", "서민금융"), ("계좌", "서민금융"),
        ("돌봄", "돌봄·요양"), ("요양", "돌봄·요양"), ("간병", "돌봄·요양"),
        ("문화", "문화·여가"), ("여가", "문화·여가"),
        ("긴급", "안전·위기"), ("위기", "안전·위기"),
    ]:
        if kw in r:
            return val
    return None


# 정수 나이를 복지로 생애주기 6단계로 매핑
def age_to_life_cycle(age: int) -> str:
    if age <= 5:
        return "영유아"
    if age <= 12:
        return "아동"
    if age <= 18:
        return "청소년"
    if age <= 34:
        return "청년"
    if age <= 64:
        return "중장년"
    return "노년"


# 정규식·사전으로 정형 슬롯(지역·나이·생애주기·가구상황·제도명)을 선추출
def extract_slots_rule(text: str) -> WelfareSlots:
    data: dict = {
        "region_sido": None,
        "region_sigungu": None,
        "age": None,
        "life_cycle": None,
        "household_type": [],
        "interest_theme": [],
        "service_name": None,
        "query_keywords": [],
    }

    m_sido = SIDO_RE.search(text)
    if m_sido:
        data["region_sido"] = normalize_sido(m_sido.group(1))

    for m_sgg in SIGUNGU_RE.finditer(text):
        cand = m_sgg.group(1)
        if cand not in SIGUNGU_STOPWORDS and not cand.endswith(
            ("서울시", "부산시", "인천시", "대구시", "광주시", "대전시", "울산시", "세종시")
        ):
            data["region_sigungu"] = cand
            break

    m_age = AGE_RE.search(text)
    if m_age:
        age_val = int(m_age.group(1))
        if 0 <= age_val <= 120:
            data["age"] = age_val
            data["life_cycle"] = age_to_life_cycle(age_val)

    if not data["life_cycle"]:
        for kw, val in [
            ("임신", "임신·출산"), ("출산", "임신·출산"), ("아기 낳", "임신·출산"), ("산후", "임신·출산"),
            ("영유아", "영유아"), ("신생아", "영유아"), ("어린이집", "영유아"),
            ("아동", "아동"), ("초등학생", "아동"),
            ("청소년", "청소년"), ("고등학생", "청소년"), ("중학생", "청소년"),
            ("청년", "청년"), ("대학생", "청년"),
            ("중장년", "중장년"),
            ("노년", "노년"), ("노인", "노년"), ("어르신", "노년"), ("독거노인", "노년"), ("할머니", "노년"), ("할아버지", "노년"),
        ]:
            if kw in text:
                data["life_cycle"] = val
                break

    for kw, val in [
        ("한부모", "한부모·조손"), ("조손", "한부모·조손"), ("혼자 키우", "한부모·조손"),
        ("다자녀", "다자녀"), ("셋째", "다자녀"), ("아이 셋", "다자녀"), ("애가 셋", "다자녀"),
        ("장애인", "장애인"), ("장애가", "장애인"),
        ("다문화", "다문화·탈북민"), ("탈북", "다문화·탈북민"),
        ("보훈", "보훈대상자"), ("국가유공자", "보훈대상자"),
        ("1인가구", "1인가구"), ("1인 가구", "1인가구"), ("독거", "1인가구"), ("혼자 살", "1인가구"), ("혼자 사", "1인가구"),
        ("저소득", "저소득"), ("기초수급", "저소득"), ("차상위", "저소득"), ("기초생활수급", "저소득"),
    ]:
        if kw in text and val not in data["household_type"]:
            data["household_type"].append(val)

    # 구체적 급여명(예: 생계급여)을 포괄명(기초생활수급)보다 우선 매칭
    ordered_services = sorted(KNOWN_SERVICES, key=lambda s: (s == "기초생활수급", -len(s)))
    compact = text.replace(" ", "")
    for svc in ordered_services:
        if svc.replace(" ", "") in compact:
            data["service_name"] = svc
            break

    return WelfareSlots.model_validate(data)


# 여러 슬롯 계층(이전 턴 누적 < LLM 추출 < 현재 턴 규칙 추출)을 순서대로 병합
def merge_slots(*slot_layers: Optional[WelfareSlots]) -> WelfareSlots:
    merged: dict = {
        "region_sido": None,
        "region_sigungu": None,
        "age": None,
        "life_cycle": None,
        "household_type": [],
        "interest_theme": [],
        "service_name": None,
        "query_keywords": [],
    }
    for layer in slot_layers:
        if layer is None:
            continue
        d = layer.model_dump()
        for scalar_key in ("region_sido", "region_sigungu", "age", "life_cycle", "service_name"):
            if d.get(scalar_key) is not None:
                merged[scalar_key] = d[scalar_key]
        for list_key in ("household_type", "interest_theme", "query_keywords"):
            for item in d.get(list_key, []):
                if item and item not in merged[list_key]:
                    merged[list_key].append(item)
    return WelfareSlots.model_validate(merged)
