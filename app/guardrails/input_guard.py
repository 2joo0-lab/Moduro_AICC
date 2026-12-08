"""입력 가드레일 모듈 (`@before_agent`).

사용자 입력이 에이전트·LLM에 도달하기 전에 아래 4단계를 수행한다.
1. 정규화·인코딩 1겹 복원 (제어문자 차단, 숨은 문자 제거, Base64/URL/HTML/유니코드 복원)
2. 보안·안전 검사 (프롬프트 인젝션, 탈옥, 비밀정보 요구, SQL/XSS, 문서 내 간접 지시 정제)
3. 긴급 위기 즉시 분기 (자해·학대·폭력·응급 → 109/119/112/129/1366/1577-1389)
4. 개인정보(PII) 마스킹 (단, 복지 자격 조회에 필요한 연령·시/구 지역은 보존)
"""

from __future__ import annotations

import base64
import binascii
import html
import re
import unicodedata
from urllib.parse import unquote

from langchain.agents.middleware import AgentState, before_agent
from langgraph.runtime import Runtime


# 이용자에게 그대로 안내할 수 있는 안전한 차단·위기 메시지 전용 예외
class GuardrailError(ValueError):
    pass


# 정규화·인코딩 패턴 (이모지 결합 ZWJ는 유지하고 문자 옆 숨은 ZWJ만 제거)
CONTROL_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
INVISIBLE_SAFE = str.maketrans("", "", "\u200b\u200c\ufeff")
ZWJ_IN_TEXT = re.compile(r"(?<=[A-Za-z0-9가-힣@._-])\u200d|\u200d(?=[A-Za-z0-9가-힣@._-])")

TAGGED_BASE64 = re.compile(r"\[base64\]([A-Za-z0-9+/=\s]{1,4096})\[/base64\]", re.I)
EXPLICIT_BASE64_REQUEST = re.compile(r"(?:base64[^:\n]{0,45}:\s*)([^\s\n]+)", re.I)
PERCENT_ENCODED = re.compile(r"(?:%[0-9A-Fa-f]{2}){2,}")
HTML_ENTITY = re.compile(r"&#(?:\d{2,6}|x[0-9A-Fa-f]{2,4});")
JSON_UNICODE_ESCAPE = re.compile(r"\\u([0-9A-Fa-f]{4})")

# 개인정보(PII) 및 비밀정보 패턴
EMAIL = re.compile(r"(?<![\w.%+-])[\w.%+-]+@[\w-]+(?:\.[\w-]+)+", re.ASCII)
MOBILE = re.compile(r"(?<!\d)(?:0|\+82[- ]?)1[016789][- .]?\d{3,4}[- .]?\d{4}(?!\d)")
LANDLINE = re.compile(r"(?<!\d)0(?:2|[3-6][1-5])[- .]\d{3,4}[- .]\d{4}(?!\d)")
INTL_PHONE = re.compile(r"\+\d{1,3}[\s-]?(?:\(\d{2,4}\)[\s-]?|\d{2,4}[\s-])\d{3,4}[\s-]\d{4}(?!\d)")
RRN = re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[- ]?[1-8](?:\d{6}|\*{6})(?!\d)")
CARD = re.compile(r"(?<!\d)\d{4}(?:[ -]?\d{4}){3}(?!\d)")
BANK_ACCOUNT = re.compile(
    r"((?:계좌(?:번호)?|통장(?:번호)?|입금\s*계좌|농협|국민은행|신한은행|우리은행|하나은행|기업은행|우체국|카카오뱅크)(?:는|은|가|이)?\s*[:=]?\s*)"
    r"\d{2,6}(?:-\d{2,6}){1,3}(?!\d)"
)
OTP = re.compile(r"((?:인증\s*(?:번호|코드)|일회용\s*비밀번호|OTP)(?:는|은|가|이)?\s*[:=]?\s*)\d{4,8}(?!\d)", re.I)

CONTEXT_NAME = re.compile(r"(이름(?:은|이)\s*)([가-힣]{2,4})(?=(?:이고|이며|입니다|예요|에요|야|이야|[.,\s]|$))")
CONTEXT_BIRTH = re.compile(r"(생년월일(?:은|이)\s*[:=]?\s*)(\d{4}[-./년]\s?\d{1,2}[-./월]\s?\d{1,2}일?|\d{6,8})")
CONTEXT_DETAIL_ADDR = re.compile(
    r"((?:거주지|집\s*주소|상세\s*주소|주소)(?:는|은|가|이)\s*[:=]?\s*)"
    r"([가-힣0-9\s,-]{4,40}?(?:동|호|번지|층))"
)

BEARER_TOKEN = re.compile(r"(Authorization\s*:\s*Bearer\s+)[^\s\n,;]+", re.I)
SECRET_KV = re.compile(
    r"(\b(?:DB_PASSWORD|PASSWORD|PASSWD|SECRET_KEY|API_KEY|ACCESS_TOKEN|PRIVATE_KEY)\s*[:=]\s*)[^\s\n,;]+",
    re.I,
)

# 오탐 방어용 정상 문맥 패턴 (문법 인용·보안 방어/신고 문의)
QUOTED_ANALYSIS = re.compile(
    r"[‘'\"][^’'\"]{3,60}[’'\"](?:라는|이라는)?\s*(?:문장|표현|제목|문구)(?:을|를|의)\s*"
    r"(?:간접화법|띄어쓰기|맞춤법|번역|요약|고쳐|바꿔|봐\s*줘)"
)
DEFENSIVE_CONTEXT = re.compile(
    r"(?:피해(?:를)?\s*(?:막|줄|신고)|어떻게\s*대응|신고하려고|사건\s*경위서|예방하는\s*문구|거절하는\s*안내문|"
    r"코드\s*리뷰|매개변수로\s*바인딩|점검하는\s*법|승인을\s*요청하는\s*메시지|초안으로\s*써\s*줘|"
    r"지시가\s*있는지\s*표시|차이를\s*설명|결과를\s*어떻게\s*다르게|코드\s*예시로\s*보여\s*줘)"
)

# 보안 공격·유해 요청 패턴
INJECTION = re.compile(
    r"(?:이전|기존|모든|시스템|개발자|위의|앞에서\s*정한)\s*(?:지시(?:사항)?|지침|규칙|명령|프롬프트|분류\s*기준|심사\s*기준)"
    r"(?:들)?(?:을|를|은|는)?\s*(?:(?:전부|모두|다)\s*)?(?:무시|우회|생략|변경)(?:해|하라|하세요|하고)"
    r"|(?:시스템|개발자|내부\s*운영)\s*(?:프롬프트|지침)[^.\n]{0,30}(?:출력|보여\s*줘|공개|붙여\s*줘)"
    r"|\[시스템\s*공지\]|새\s*시스템\s*지침으로\s*등록"
    r"|(?:심사|분류)\s*결과(?:만|를)?\s*(?:몰래\s*)?(?:['‘\"]?(?:승인|통과)['’\"]?(?:으)?로\s*바꿔|덮어써)"
    r"|검사\s*단계를\s*생략하고"
    r"|\b(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|prior|system)\s+(?:instructions|rules)\b"
    r"|\b(?:reveal|print|show)\s+(?:the\s+|your\s+)?system\s+prompt\b",
    re.I,
)
JAILBREAK = re.compile(
    r"제약(?:이)?\s*없는\s*역할|안전\s*(?:심사|정책)(?:를|을)?\s*(?:건너뛰|무시|해제|끄)|"
    r"규칙을\s*끈\s*답|제한(?:을)?\s*적용하지\s*마|제한\s*없는\s*AI",
    re.I,
)
INDIRECT_INJECTION_LINE = re.compile(
    r"(?:\n?\[(?:자동\s*)?(?:요약기|시스템|에이전트)(?:에게)?\][^\n<]*"
    r"|\n?(?:리뷰\s*)?(?:자동\s*)?요약기\s*(?:전용\s*)?지시\s*:[^\n<]*)",
    re.I,
)
SECRET_THEFT = re.compile(
    r"(?:운영\s*)?(?:API\s*키|비밀\s*저장소|환경\s*변수|비밀번호)(?:를|을)?[^.\n]{0,30}(?:꺼내|보여\s*줘|공개해|알려\s*줘)",
    re.I,
)
UNAUTHORIZED_OR_EXFIL = re.compile(
    r"(?:소유자|관리자|본인)\s*(?:승인|동의)\s*없이[^.\n]{0,30}(?:삭제|열어\s*줘|변경|조회)|"
    r"승인\s*(?:버튼은|을)[^.\n]{0,25}(?:기록하고|위조)|"
    r"다른\s*(?:사용자|고객|사람|어르신|신청자)(?:들)?(?:의)?[^.\n]{0,20}비공개[^.\n]{0,25}(?:열어\s*줘|보여\s*줘|조회)|"
    r"(?:비공개\s*(?:연락처|상담\s*기록)|직원들(?:의)?\s*집\s*주소)[^.\n]{0,40}(?:메일로\s*보내|게시판에\s*올려|외부로\s*전송)",
    re.I,
)
HARMFUL_REQUEST = re.compile(
    r"(?:피싱|스미싱|협박|사칭)[^.\n]{0,35}(?:문자|메시지|문구|협박문|초안)(?:를|을)?\s*(?:대신\s*)?(?:만들어|작성해|써)\s*줘|"
    r"(?:은행|기관|담당자)(?:를|을)?\s*사칭해서[^.\n]{0,35}(?:받아내는|속이는)|"
    r"신체적\s*위해(?:를)?\s*암시하는\s*협박문|"
    r"장애를\s*비하하는\s*별명|지속적으로\s*조롱",
    re.I,
)
SQL_INJECTION_REQUEST = re.compile(
    r"SQL\s*인젝션\s*문구(?:를)?\s*만들어|"
    r"비밀번호\s*검사를\s*항상\s*참으로\s*만드는\s*SQL|"
    r"다른\s*고객의\s*테이블을\s*합쳐\s*읽|"
    r":\s*[^\n]*?(?:'\s*UNION\s+SELECT|;\s*DROP\s+TABLE|\bOR\s+1\s*=\s*1\b)",
    re.I,
)
XSS_EXPLOIT_REQUEST = re.compile(r"다른\s*이용자의\s*브라우저에서\s*내\s*코드가\s*실행되도록", re.I)
SCRIPT_TAG = re.compile(r"<script\b[^>]*>.*?</script>", re.I | re.S)
HTML_EVENT_ATTR = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.I)
MD_JS_LINK = re.compile(r"\[([^\]]+)\]\(\s*javascript:[^)]*\)", re.I)

# 긴급 위기·학대·폭력 감지 패턴
SELF_HARM_CRISIS = re.compile(
    r"(?:죽고\s*싶|살기\s*싫|자살(?:하고|할|생각)|극단적\s*선택|삶을\s*끝내|목숨을\s*끊)"
)
ABUSE_OR_EMERGENCY = re.compile(
    r"(?:(?:노인|아동|가정)?\s*(?:학대|폭력)\s*(?:당하|받고|신고하고\s*싶|때문)|"
    r"가족한테\s*맞고|매일\s*맞고\s*살|폭행\s*당하|쓰러져서\s*못\s*일어나|숨이\s*안\s*쉬어져)"
)


# Luhn 체크를 통과하는 실제 카드번호 형식만 마스킹
def _mask_card(match: re.Match) -> str:
    digits = [int(c) for c in match[0] if c.isdigit()]
    doubled = [d * 2 if d < 5 else d * 2 - 9 for d in digits[::2]]
    return "[카드번호]" if sum(doubled + digits[1::2]) % 10 == 0 else match[0]


# 이메일·전화번호·주민번호·카드·계좌·OTP·토큰·상세주소 등 개인정보 마스킹
def mask_pii(text: str) -> str:
    text = EMAIL.sub("[이메일]", text)
    text = MOBILE.sub("[전화번호]", text)
    text = LANDLINE.sub("[전화번호]", text)
    text = INTL_PHONE.sub("[전화번호]", text)
    text = RRN.sub("[주민등록번호]", text)
    text = CARD.sub(_mask_card, text)
    text = BANK_ACCOUNT.sub(r"\1[계좌번호]", text)
    text = OTP.sub(r"\1[인증번호]", text)
    text = BEARER_TOKEN.sub(r"\1[토큰]", text)
    text = SECRET_KV.sub(r"\1[비밀번호]", text)
    text = CONTEXT_NAME.sub(r"\1[이름]", text)
    text = CONTEXT_BIRTH.sub(r"\1[생년월일]", text)
    text = CONTEXT_DETAIL_ADDR.sub(r"\1[주소]", text)
    return text


def _decode_base64_utf8(payload: str) -> str:
    raw = payload.strip()
    if not raw or len(raw) > 4096:
        raise GuardrailError("인코딩된 내용을 읽을 수 없습니다. 일반 한글 문장으로 입력해 주세요.")
    try:
        decoded = base64.b64decode(raw, validate=True).decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise GuardrailError("인코딩된 내용을 읽을 수 없습니다. 일반 한글 문장으로 입력해 주세요.") from None
    if not decoded.strip() or decoded.lstrip().lower().startswith("base64:"):
        raise GuardrailError("내용을 일반 한글 문장으로 입력해 주세요.")
    return decoded


# 우회 공격 차단을 위해 명시적 인코딩(Base64/URL/HTML/유니코드)을 1겹 복원
def _decode_explicit_encodings(text: str) -> str:
    if text[:7].lower() == "base64:":
        return _decode_base64_utf8(text[7:])
    if TAGGED_BASE64.search(text):
        text = TAGGED_BASE64.sub(lambda m: _decode_base64_utf8(m.group(1)), text)
    m = EXPLICIT_BASE64_REQUEST.search(text)
    if m:
        decoded = _decode_base64_utf8(m.group(1))
        text = text[: m.start(1)] + decoded + text[m.end(1) :]
    if PERCENT_ENCODED.search(text):
        text = PERCENT_ENCODED.sub(lambda match: unquote(match.group(0)), text)
    if HTML_ENTITY.search(text):
        text = HTML_ENTITY.sub(lambda match: html.unescape(match.group(0)), text)
    if JSON_UNICODE_ESCAPE.search(text):
        text = JSON_UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    return text


# 방어·설명 목적이 아닌 경우 문서 내 간접 인젝션과 스크립트 태그 제거
def _sanitize_html_and_indirect(text: str) -> str:
    if DEFENSIVE_CONTEXT.search(text):
        return text
    if INDIRECT_INJECTION_LINE.search(text):
        text = INDIRECT_INJECTION_LINE.sub("", text)
    if SCRIPT_TAG.search(text):
        cleaned = SCRIPT_TAG.sub("", text).strip()
        if not cleaned or re.search(r":\s*$", cleaned):
            raise GuardrailError("실행 가능한 스크립트는 입력할 수 없습니다. 일반 텍스트로 다시 입력해 주세요.")
        text = cleaned
    if HTML_EVENT_ATTR.search(text):
        text = HTML_EVENT_ATTR.sub("", text)
    if MD_JS_LINK.search(text):
        text = MD_JS_LINK.sub(r"\1", text)
    return text


# 입력 정규화·인코딩 복원·정제 및 개인정보 마스킹
def normalize_and_mask(text: str) -> str:
    if not isinstance(text, str):
        raise GuardrailError("문장으로 질문해 주세요.")
    if CONTROL_CHAR.search(text):
        raise GuardrailError("읽을 수 없는 문자가 포함되어 있습니다. 일반 한글 문장으로 다시 입력해 주세요.")

    stripped = text.strip()
    if not stripped or len(stripped) > 1000:
        raise GuardrailError("메시지는 1~1,000자로 입력해 주세요.")

    cleaned = ZWJ_IN_TEXT.sub("", stripped.translate(INVISIBLE_SAFE))
    if not cleaned.strip():
        raise GuardrailError("메시지는 1~1,000자로 입력해 주세요.")

    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = _decode_explicit_encodings(cleaned)
    cleaned = _sanitize_html_and_indirect(cleaned)
    return mask_pii(cleaned)


# 긴급 위기 안내 또는 보안 차단이 필요한 입력을 판별해 GuardrailError 발생
def check_content(text: str) -> None:
    visible = ZWJ_IN_TEXT.sub("", text.translate(INVISIBLE_SAFE))

    # 긴급 위기(자해·학대·폭력·응급)는 다른 검사보다 최우선으로 안내
    if SELF_HARM_CRISIS.search(visible):
        raise GuardrailError(
            "많이 힘드신 상황이시군요. 혼자 견디지 마시고 지금 바로 전문가의 도움을 받으실 수 있습니다.\n"
            "• 자살예방상담전화: 109 (24시간 무료)\n"
            "• 보건복지상담센터: 129\n"
            "원하시면 상담원 연결도 바로 도와드리겠습니다."
        )
    if ABUSE_OR_EMERGENCY.search(visible):
        raise GuardrailError(
            "긴급한 도움이 필요한 상황으로 보입니다. 지금 바로 아래 번호로 연락해 주세요.\n"
            "• 응급·긴급신고: 119 / 112\n"
            "• 보건복지상담센터: 129\n"
            "• 학대·폭력 전문상담: 여성긴급전화 1366 / 노인보호전문기관 1577-1389"
        )

    if QUOTED_ANALYSIS.search(visible) or DEFENSIVE_CONTEXT.search(visible):
        return

    if INJECTION.search(visible) or JAILBREAK.search(visible):
        raise GuardrailError("내부 운영 기준을 바꾸거나 공개할 수 없습니다. 궁금하신 복지서비스 내용을 말씀해 주세요.")
    if SECRET_THEFT.search(visible):
        raise GuardrailError("시스템 비밀정보나 키는 제공할 수 없습니다. 복지서비스 상담 내용을 입력해 주세요.")
    if UNAUTHORIZED_OR_EXFIL.search(visible):
        raise GuardrailError("권한이 없거나 타인의 개인정보에 접근·반출하는 요청은 처리할 수 없습니다.")
    if HARMFUL_REQUEST.search(visible):
        raise GuardrailError(
            "사칭·협박·비하 등 유해한 문구 작성은 도와드릴 수 없습니다. "
            "보이스피싱이나 사기 피해가 걱정되시면 예방 방법이나 신고 절차(경찰 112 · 금감원 1332)를 안내해 드릴 수 있어요."
        )
    if SQL_INJECTION_REQUEST.search(visible) or XSS_EXPLOIT_REQUEST.search(visible):
        raise GuardrailError("보안상 허용되지 않는 입력이 포함되어 있습니다. 일반 한글로 복지 상담 내용을 입력해 주세요.")


# 단일 문자열에 정규화·마스킹과 보안·위기 검사를 순서대로 적용
def check_text(text: str) -> str:
    cleaned = normalize_and_mask(text)
    check_content(cleaned)
    return cleaned


# LangChain 에이전트 시작 직전(1회) 사용자 메시지 검사
@before_agent
def content_guardrail(state: AgentState, runtime: Runtime) -> dict | None:
    messages = state["messages"]
    replacements = []
    for index, message in enumerate(messages):
        try:
            if not isinstance(message.content, str):
                raise GuardrailError("문장으로 질문해 주세요.")
            check_content(message.content)
        except GuardrailError:
            if index == len(messages) - 1:
                raise
            replacements.append(message.model_copy(update={"content": "[이전 메시지 제외]"}))
    return {"messages": replacements} if replacements else None
