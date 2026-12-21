<div align="center">

<img src="app/static/images/logo_symbol.png" alt="Moduro Logo" width="76" />

# 모두로 (Moduro) — On-Premise 공공복지 AI 상담 에이전트

**단일 16 GB GPU 온프레미스 환경에서 실시간 음성·채팅으로 5,299개 공공복지 제도를 안내하는 AI 상담 플랫폼 (AICC)**

[![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST%20%C2%B7%20SSE%20%C2%B7%20WS-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-7--Node%20StateGraph-4F46E5?style=flat-square)](https://www.langchain.com/langgraph)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-pgvector%20%2B%20Kiwi%20BM25-336791?style=flat-square&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Ollama](https://img.shields.io/badge/Ollama-Qwen%203.5%209B%20(Q4__K__M)-0F172A?style=flat-square)](https://ollama.com/)
[![On-Premise](https://img.shields.io/badge/On--Premise-External%20Transfer%200%25-10B981?style=flat-square)](#)
[![Tests](https://img.shields.io/badge/Automated%20Tests-65%2F65%20Passing-16A34A?style=flat-square)](#-테스트-및-검증-실행)

<br />

<img src="docs/assets/moduro-architecture-live.gif" alt="Moduro Live LangGraph System Architecture" width="100%" />

</div>

---

## 프로젝트 개요

초고령사회 진입과 함께 중앙부처(461건)·지자체(4,838건) 총 **5,299건**의 공공복지 제도가 운영되고 있지만, 디지털 취약계층과 어르신은 복잡한 검색창과 행정 용어 앞에서 필요한 지원을 찾기 어렵습니다. 또한 공공기관 특성상 **망분리 환경과 개인정보 외부 전송 금지** 조건을 반드시 충족해야 합니다.

**모두로(Moduro)**는 외부 클라우드 LLM 없이 **단일 16 GB GPU 온프레미스 서버**에서 **음성 인식(STT) · LangGraph 7-Node 에이전트 · 하이브리드 복지 검색(RAG) · 실시간 음성 합성(TTS)**을 통합 구동하는 공공복지 AI 상담 에이전트입니다.

---

## 서비스 화면

| 채팅 상담 (멀티턴 슬롯 누적 · 맞춤 안내) | 실시간 음성 통화 (STT · 선응답 · TTS 스트리밍) |
| :---: | :---: |
| <img src="docs/assets/moduro-demo-chat.png" alt="Moduro Chat UI Demo" width="380" /> | <img src="docs/assets/moduro-demo-voice.png" alt="Moduro Voice Call UI Demo" width="380" /> |

---

## 핵심 아키텍처 및 기술 특징

### 1. 에이전트 입·출력 제어 파이프라인 (7-Node `StateGraph`)

<div align="center">
  <img src="docs/assets/moduro-io-pipeline.png" alt="Moduro Agent I/O Control Pipeline" width="96%" />
</div>

<br />

1. **입력 전처리 & PII 비식별 (`app/guardrails/input_guard.py`, 평균 `0.07 ms`)**
   - 제어문자 차단, 제로폭 숨은 문자 제거, `NFKC` 유니코드 정규화, 명시적 인코딩(`Base64`/`URL`/`HTML`/`\uXXXX`) 1겹 복원, 스크립트·간접 인젝션 정제
   - 형태 기반 + 문맥 기반 **13종 PII 마스킹** (신용카드 **Luhn 체크섬 검증**, 관할 시·군·구 및 복지 기준 금액 보존)
   - 입력 · 모델 미들웨어(`model_guard.py`) · 선응답(`ack_agent.py`) · 최종 출력(`output_guard.py`, 기관 유선전화 보존 `preserve_landline=True`) **4중 방어**
2. **질의 분석 및 결정론적 분기 (`app/services/intent_service.py`, `app/agents/router_node.py`)**
   - 짧은 제어 발화(`ctrl.agent`, `ctrl.repeat`, `ctrl.end`) 및 후보 선택은 LLM 없이 `0 ms` 패스트패스 처리
   - `Qwen 3.5 9B` **단 1회 호출 + Pydantic JSON Schema 강제(`UnifiedLLMOutput`)**로 `2층 인텐트(13종) · 감정(4종) · 문맥 위기(crisis_flag) · 프로필/용건 슬롯` 동시 추출
   - 로컬 9B 한계 보완: 규칙 슬롯 선추출 병합, 17개 시·도 행정구역·동명이지역 검증, 금지 슬롯 4종 차단, 자립형 질의 재작성(`build_standalone_query`), **4단 우선순위 결정론적 라우팅**
3. **선응답 ∥ 복지 검색 병렬 팬아웃 (`ack_node.py` ∥ `rag_node.py`)**
   - 비분노 RAG 턴에서 체감 대기 시간을 줄이기 위해 선응답(`≤ 1.5s`)과 5,299건 하이브리드 검색을 **병렬 실행**
   - `Kiwi 형태소 BM25 + pgvector 코사인 유사도 + RRF` 하이브리드 검색 및 관할 지역 필터로 근거 최대 3건 선별 (`Recall@1: 68.75% → 93.75%`)
4. **입·출력 Guardrail & 음성(TTS) 전용 구어체 프롬프트 (`output_guard.py`, `app/policies/prompts.py`)**
   - **입력 3-Tier 차단·이관**: 명확 위기(자살 `109·119` / 학대 `1577-1389·112` / 생존위기 `129`) `0 ms` 즉시 잠금, 월권 요청 차단, 폭언·STT 3회 실패 즉시 이관
   - **출력 8단계 검수 (`0.21 ms`)**: `<think>`·내부 유출·한자(漢字)·금지 단정어·금지 슬롯 요구·마크다운 제거, **수급 확정 단정어 검출 시 1회 교정 재생성 → 재위반 시 안전 표준 문구 폴백**
   - 어르신이 듣기 편한 **220자 · 2~3문장 구어체**, DB 근거 외 금액·연령 추측 금지, `AES` 암호화 PostgreSQL 체크포인트 영속화
5. **단일 16 GB GPU 실시간 음성 파이프라인 (`app/api/voice.py`, `tts_worker/worker.py`)**
   - 클라이언트 `Silero VAD v6` + `Cohere Transcribe 2.0 Nano` 로컬 STT
   - `VoxCPM2 LoRA` 콜센터 음색 TTS를 **Python 3.12 별도 가상환경 워커**로 격리하고 CUDA Graph + 추론 직렬화 Lock 적용

---

## 실측 성능 및 검증 지표

> **측정 환경**: 최신 `dev` 기준 · RTX 5080 Laptop 16 GB · PostgreSQL (`welfare_search_documents` 5,299건) · Ollama `qwen3.5:9b-q4_K_M` (`num_ctx=4096`, `think=False`)

<div align="center">
  <img src="docs/assets/moduro-kpi-dashboard.png" alt="Moduro Verified KPI Dashboard" width="96%" />
</div>

<br />

| 영역 | 지표 | 실측 결과 | 검증 근거 |
|---|---|---|---|
| **응답 속도** | 입력 가드 · PII 마스킹 | **0.07 ms** (`0.065 ms`) | 1,000회 반복 실측 |
| **응답 속도** | 출력 가드레일 8단계 검수 | **0.21 ms** (`0.208 ms`) | 1,000회 반복 실측 |
| **검색 속도** | 5,299건 Kiwi 하이브리드 검색 | **P50 8.27 ms** (P95 22.58 ms) | 라이브 DB 10질의 실측 |
| **응답 속도** | Warm 1턴 합계 (`질의 분석 + 응답 생성`) | **3.16 s** (선응답 `≤ 1.5 s`) | Q4_K_M vs Q8_0 비교 실측 |
| **검색 정확도** | 하이브리드 검색 `Recall@1` | **68.75% → 93.75%** | Kiwi BM25 + pgvector + RRF |
| **라우팅 정확도** | 복합·부정 발화 RAG 라우팅 | **42.9% → 100% (14/14, +57.1%p)** | [docs/rag-routing-evaluation.md](docs/rag-routing-evaluation.md) |
| **안전 · 보안** | 33시나리오 79턴 PII 원문 유출 | **0건 (100% 비식별)** | `evals/run_eval.py --offline` |
| **안전 · 보안** | 라이브 안전 시나리오 금지어 무위반 | **19 / 19 (100%)** | `evals/run_eval.py --live --fast` |
| **품질 검증** | 백엔드 · 가드레일 · 음성 PCM 자동 테스트 | **65 / 65 통과 (100%)** | `unittest` 46 + 가드레일 10 + Node PCM 9 |
| **온프레미스 자원** | 단일 GPU 실측 VRAM | **12.3 GB / 16 GB** (여유 3.3 GB) | `nvidia-smi` 실측 (`12,605 MiB`) |

---

## 기술 스택

| 구분 | 기술 |
|---|---|
| **Backend & Orchestration** | Python 3.13+, FastAPI, Uvicorn, LangGraph, LangChain, Pydantic v2, SQLAlchemy 2, `uv` |
| **Local LLM** | Ollama (`qwen3.5:9b-q4_K_M`, `num_ctx=4096`, `think=False`) |
| **Database & Search** | PostgreSQL, `pgvector` (HNSW), `kiwipiepy`, `bm25s`, RRF Hybrid Search, `pycryptodome` (AES Checkpointer) |
| **Voice (Optional)** | `silero-vad` v6, `CohereLabs/cohere-transcribe-2.0-nano` (STT), `openbmb/VoxCPM2` + LoRA (Python 3.12 격리 워커 TTS) |
| **Frontend / Demo UI** | Jinja2, Vanilla JS, WebSocket(`/voice`), SSE Streaming(`/api/v1/...`), AudioWorklet PCM 재생 |

---

## 프로젝트 구조

```text
Moduro_AICC/
├── app/
│   ├── main.py                      # FastAPI 진입점, 헬스체크, 라우터 등록
│   ├── agent.py                     # AgentService (LangGraph 실행 및 스트리밍 제어)
│   ├── agents/                      # LangGraph 7-Node 구현
│   │   ├── graph.py                 # StateGraph(CounselState) 토폴로지 및 병렬 팬아웃 정의
│   │   ├── state.py                 # CounselState · TurnContext 정의
│   │   ├── guard_node.py            # 01 입력 전처리 · PII 마스킹 · 0ms 위기/보안 차단
│   │   ├── intent_node.py           # 02 질의 분석 · 후보 선택 · 맥락 복원
│   │   ├── router_node.py           # 03 4단 우선순위 결정론적 분기
│   │   ├── ack_node.py              # 04 비분노 RAG 병렬 선응답 생성
│   │   ├── rag_node.py              # 05 5,299건 하이브리드 복지 DB 검색 연동
│   │   ├── answer_node.py           # 06 DB 근거 기반 220자 구어체 스트리밍 응답 생성
│   │   └── output_node.py           # 07 출력 검수 · 금지 단정어 1회 교정 재생성
│   ├── guardrails/                  # 입·출력·모델 미들웨어 가드레일
│   │   ├── input_guard.py           # 정규화 · 13종 PII 마스킹(Luhn) · 3-Tier 위기/보안 규칙
│   │   ├── model_guard.py           # ToolMessage 간접 인젝션·PII 정제 및 대화 길이 예산
│   │   └── output_guard.py          # 8단계 출력 검수 · 한자/유출 차단 · 220자 구어체 정제
│   ├── policies/                    # 외재화된 정책·사전·프롬프트
│   │   ├── prompts.py               # 시스템·구어체·선응답 프롬프트
│   │   ├── intent_policy.json       # 2층 인텐트 · 슬롯 페어 표 · 되묻기 템플릿
│   │   ├── guardrail_messages.json  # 3-Tier 위기 · 안전 폴백 고정 안내 문구
│   │   ├── regions.json             # 17개 시·도 행정구역 및 일반구 매핑 사전
│   │   └── slot_lexicon.json        # 구어체 별칭 · 한글 수사 · 제도명 사전
│   ├── rag/                         # Kiwi BM25 + pgvector 하이브리드 검색 엔진
│   ├── api/                         # REST / SSE / WebSocket(`/voice`, `/tts`, `/call`) 라우터
│   ├── services/                    # IntentService, PipelineRouter, AckAgent, STT/TTS, Chat
│   ├── schemas/                     # Pydantic 스키마 (`UnifiedLLMOutput`, `CallState`, `WelfareSlots`)
│   ├── db/ & models/ & repositories/# PostgreSQL 연동 및 AES 암호화 Checkpointer
│   └── static/ & templates/         # 모두로 웹 · 실시간 음성 통화 UI
├── tts_worker/                      # Python 3.12 격리 VoxCPM2 LoRA TTS 워커
├── scripts/                         # DB 체크포인트 마이그레이션 · BM25/벡터 재색인 스크립트
├── sql/                             # 검색 뷰 · BM25 · pgvector SQL 스키마
├── tests/                           # 단위·가드레일·음성 PCM 자동 테스트 + 독립 음성 데모
├── evals/                           # 33시나리오 오프라인/라이브 평가기 및 골든 데이터셋 v1.3
└── docs/                            # 아키텍처·워크플로우·RAG 라우팅 평가·음성 설치 가이드
```

---

## 빠른 시작 (Quick Start)

> 음성(STT/TTS) 모델이 없는 환경에서도 기본 텍스트 API(`/api/v1/*`, `/health`)와 전체 자동 테스트는 그대로 동작합니다.

### 1. 의존성 설치
[uv](https://docs.astral.sh/uv/getting-started/installation/), PostgreSQL(pgvector 확장), Ollama가 필요합니다. (Python 버전은 `.python-version` 기준 `3.13+`)

```bash
# 기본 백엔드 + BM25 검색 의존성 설치
uv sync --locked

# (선택) 벡터 임베딩/리랭커 사용 시
uv sync --locked --extra rag

# (선택) 로컬 음성 입력(STT · Silero VAD) 사용 시
uv sync --locked --extra voice
```

### 2. 환경 변수 설정 (`.env`)
```bash
cp -n .env.example .env
```

`.env`에 PostgreSQL 접속 정보, Ollama 모델, AES 체크포인트 암호화 키를 설정합니다.
```bash
# 32바이트 AES 키 생성 예시
uv run python -c "import secrets; print(secrets.token_urlsafe(24))"
```

```dotenv
DATABASE_URL=postgresql+psycopg://DB_USER:DB_PASSWORD@127.0.0.1:5432/welfare_chatbot
LANGGRAPH_AES_KEY=YOUR_GENERATED_AES_KEY
LLM_MODEL=qwen3.5:9b-q4_K_M
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_NUM_CTX=4096
OLLAMA_KEEP_ALIVE=-1
RAG_SEARCH_MODE=hybrid
```

<details>
<summary><strong>전체 환경 변수 참고표 펼치기</strong></summary>

| 변수 | 기본값 | 설명 |
|---|---|---|
| `DATABASE_URL` | 필수 | `postgresql+psycopg://` 형식 DB 접속 주소 (DB명: `welfare_chatbot`) |
| `LANGGRAPH_AES_KEY` | 필수 | 체크포인트 메시지 본문 AES 암호화 키 (UTF-8 16/24/32바이트) |
| `LLM_MODEL` | 필수 | Ollama 모델명 및 태그 (권장: `qwen3.5:9b-q4_K_M`) |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | 로컬 Ollama 서버 주소 |
| `LLM_TIMEOUT_SECONDS` | `30` | Ollama 요청 타임아웃(초, 1~120) |
| `DB_TIMEOUT_MS` | `10000` | PostgreSQL SQL 타임아웃(ms, 1000~60000) |
| `MAX_TOOL_CALLS` | `4` | 요청당 도구 호출 한도 (1~12) |
| `MAX_MODEL_CALLS` | `14` | 요청당 모델 호출 한도 (2~40) |
| `RAG_SEARCH_MODE` | `hybrid` | `hybrid` / `bm25` / `embedding` / `none` |
| `EMBEDDING_MODEL` | 빈 값 | 벡터 검색 사용 시 Hugging Face 모델 ID 또는 로컬 경로 |
| `RERANKER_MODEL` | 빈 값 | Cross-Encoder 리랭커 사용 시 모델 ID |
| `STT_MODEL` | `CohereLabs/cohere-transcribe-2.0-nano` | 로컬 STT 모델 ID |
| `ACK_TIMEOUT_SECONDS` | `1.5` | 선응답 제한 시간(초, 초과 시 규칙 문구 폴백) |

</details>

### 3. PostgreSQL · Ollama · DB 복원 · 검색 색인 준비

> 이 저장소에는 빈 채팅/세션 테이블 스키마([sql/chat_schema.sql](sql/chat_schema.sql))와 중앙(461건)·지자체(4,838건) 총 **5,299건 공공복지 원본 데이터**([sql/welfare_public_data.sql.gz](sql/welfare_public_data.sql.gz))가 포함되어 있습니다.

```bash
# 1) Ollama 실행 및 모델 준비
ollama serve
ollama pull qwen3.5:9b-q4_K_M

# 2) PostgreSQL 빈 DB 생성 후 채팅 스키마 + 5,299건 공공복지 데이터 1회 복원
#    (PostgreSQL에서 먼저 CREATE DATABASE welfare_chatbot; 실행 필요)
uv run python scripts/restore_db.py

# 3) AES 암호화 LangGraph 체크포인트 테이블 생성
uv run --locked python -m scripts.migrate_message_checkpoints --schema-only

# 4) 검색 확장 설치 및 BM25 색인 구축 (벡터 포함 시 --extra rag + scripts/reindex_welfare.py)
uv run python scripts/install_search_extensions.py
uv run python scripts/reindex_welfare.py --bm25-only
```

> 기존 `messages.content` 컬럼이 있는 DB에서 암호화 체크포인트로 이관하려면 `uv run --locked python -m scripts.migrate_message_checkpoints`를 실행합니다.

<details>
<summary><strong>음성 기능(STT · VoxCPM2 LoRA TTS) 새 PC 세팅 명령어 펼치기</strong></summary>

이 저장소에는 콜센터 LoRA 가중치(`tts_worker/adapters/callcenter/lora_weights.safetensors`), 참조 음성(`tts_worker/ref/ref.wav`, `ref.txt`), 기본 안내 음원(`app/static/audio/greeting-*.wav`, `wait-*.wav`)이 이미 포함되어 있습니다. 새 PC에서는 아래 3단계만 실행하면 음성 기능까지 동일하게 구동됩니다.

```powershell
# 1) 메인 환경에 STT(Silero VAD · Cohere Transcribe) 의존성 설치
uv sync --locked --extra voice

# 2) Python 3.12 격리 TTS 워커 가상환경 생성 및 패키지 설치 (Windows CUDA 12.8 기준)
uv venv tts_worker/.venv --python 3.12
uv pip install --python tts_worker/.venv/Scripts/python.exe torch==2.8.0+cu128 torchaudio==2.8.0+cu128 --index-url https://download.pytorch.org/whl/cu128
uv pip install --python tts_worker/.venv/Scripts/python.exe -r tts_worker/requirements.txt --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match

# 3) VoxCPM2 베이스 모델 로컬 캐시 다운로드 (오프라인 추론용)
hf download openbmb/VoxCPM2 --revision 7936080b41163874f38610f46f438e2c0757f9fd
```

자세한 옵션 및 트러블슈팅은 [docs/voice_setup_guide.md](docs/voice_setup_guide.md)를 참고하세요.

</details>

### 4. 서버 실행 및 헬스체크

```bash
# 프로덕션 실행 (http://127.0.0.1:8000 · Swagger: /docs)
uv run chatbot

# 개발용 자동 리로드 실행
uv run uvicorn app.main:app --reload
```

```bash
# 서버 헬스체크
curl -i http://127.0.0.1:8000/health
```

<details>
<summary><strong>Ollama 직접 응답 확인 및 트러블슈팅 펼치기</strong></summary>

```bash
uv run python -c "from app.core.models import make_model; from app.core.settings import load_settings; print(make_model(load_settings()).invoke('OK라고만 답해줘.', think=False).content)"
```

| 증상 | 확인 항목 |
|---|---|
| `DB_UNAVAILABLE` | PostgreSQL 실행 여부, `DATABASE_URL` 접속 정보, `welfare_chatbot` DB 존재 여부 |
| `LLM_UNAVAILABLE` / `not_configured` | `LLM_MODEL`, `OLLAMA_BASE_URL` 설정 여부 및 셸 환경변수 덮어쓰기 여부 |
| `CONFIG_INVALID` | 숫자형 환경 변수의 허용 범위 확인 |
| 모델 연결/조회 실패 | `ollama serve` 실행 상태 및 `ollama list`의 정확한 태그 일치 여부 |

**RAG 검색 진단 로그**: `.env`에 `RAG_SEARCH_DEBUG=true` 설정 시 콘솔과 `.rag-debug/search-*.json`에 `context_resolution → query_rewrite → query_expansion → retrieval → select_final_evidence` 단계별 트레이스가 기록됩니다. *(로컬 디버깅 전용 `RAG_SEARCH_DEBUG_PAYLOADS=true` 옵션 지원)*

</details>

---

## 테스트 및 검증 실행

PostgreSQL·Ollama 서버가 꺼져 있어도 오프라인 자동 검증 65개 테스트와 PII 유출 검사를 즉시 실행할 수 있습니다. *(2번 가드레일 계약 테스트는 `.env` 또는 환경 변수에 `DATABASE_URL`, `LLM_MODEL`, `LANGGRAPH_AES_KEY` 값이 설정되어 있어야 합니다.)*

```bash
# 1) Python 백엔드 단위·통합 테스트 (46건)
uv run python -m unittest discover -s tests

# 2) 입·출력 가드레일·PII 마스킹·계약 검증 (10개 그룹)
uv run python tests/test_front_and_output.py

# 3) 실시간 음성 PCM 스트리밍 재생 테스트 (9건, Node.js 필요)
node --test tests/call_playback.test.mjs tests/pcm_output.test.mjs

# 4) 33개 상담 시나리오 오프라인 안전·PII 유출 검증 (79턴)
uv run python evals/run_eval.py --offline

# 5) (Ollama + PostgreSQL 구동 시) 핵심 17개 시나리오 라이브 평가
uv run python evals/run_eval.py --live --fast
```

---

## 주요 문서

- [음성 기능(STT · TTS · 선응답) 설치 및 사용 가이드](docs/voice_setup_guide.md)
- [RAG 라우팅 개선 및 560회 회귀 평가 리포트](docs/rag-routing-evaluation.md)
- [에이전트 워크플로우 설계서 (v2.6)](docs/agent_workflow_v2.6.md)
- [골든 데이터셋 평가 가이드 (v1.3)](evals/evaluation_guide_v1.3.md)
