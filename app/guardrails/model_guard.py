"""모델 호출 직전 가드레일 모듈 (`@before_model`).

RAG 검색 문서나 외부 OpenAPI/DB 도구 실행 결과(`ToolMessage`)에 숨어 있을 수 있는
간접 프롬프트 인젝션과 개인정보를 LLM 호출 직전에 정제하고, 대화 길이 예산을 확인한다.
"""

from __future__ import annotations

from langchain.agents.middleware import AgentState, before_model
from langchain.messages import ToolMessage
from langgraph.runtime import Runtime

from app.guardrails.input_guard import INDIRECT_INJECTION_LINE, GuardrailError, mask_pii

MAX_CONVERSATION_MESSAGES = 200


# 매 LLM 호출 직전 도구 결과(RAG 문서 등)의 간접 인젝션 제거 및 PII 마스킹
@before_model
def model_input_guardrail(state: AgentState, runtime: Runtime) -> dict | None:
    messages = state["messages"]
    if len(messages) > MAX_CONVERSATION_MESSAGES:
        raise GuardrailError("대화가 너무 길어졌습니다. 새 대화를 열어 다시 질문해 주세요.")

    replacements = []
    for message in messages:
        if isinstance(message, ToolMessage) and isinstance(message.content, str):
            sanitized = mask_pii(INDIRECT_INJECTION_LINE.sub("", message.content))
            if sanitized != message.content:
                replacements.append(message.model_copy(update={"content": sanitized}))
    return {"messages": replacements} if replacements else None
