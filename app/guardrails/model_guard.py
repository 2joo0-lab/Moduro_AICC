"""모델 호출 직전 가드레일 모듈 (`@before_model`).

RAG 검색 문서나 외부 OpenAPI/DB 도구 실행 결과(`ToolMessage`)에 숨어 있을 수 있는
간접 프롬프트 인젝션과 개인정보를 LLM 호출 직전에 정제하고, 대화 길이 예산을 확인한다.
"""

from __future__ import annotations

from langchain.agents.middleware import AgentState, before_model
from langchain.messages import ToolMessage
from langgraph.runtime import Runtime

from app.core.settings import DEFAULT_MAX_CONVERSATION_MESSAGES
from app.guardrails.input_guard import INDIRECT_INJECTION_LINE, GuardrailError, mask_pii

MAX_CONVERSATION_MESSAGES = DEFAULT_MAX_CONVERSATION_MESSAGES


# Settings의 max_conversation_messages를 주입받아 @before_model 가드레일 생성
def make_model_input_guardrail(max_messages: int = DEFAULT_MAX_CONVERSATION_MESSAGES):
    @before_model
    def _guardrail(state: AgentState, runtime: Runtime) -> dict | None:
        messages = state["messages"]
        if len(messages) > max_messages:
            raise GuardrailError("대화가 너무 길어졌습니다. 새 대화를 열어 다시 질문해 주세요.")

        replacements = []
        for message in messages:
            if isinstance(message, ToolMessage) and isinstance(message.content, str):
                sanitized = mask_pii(INDIRECT_INJECTION_LINE.sub("", message.content))
                if sanitized != message.content:
                    replacements.append(message.model_copy(update={"content": sanitized}))
        return {"messages": replacements} if replacements else None

    return _guardrail


# 기본 한도(200)를 사용하는 모델 입력 가드레일
model_input_guardrail = make_model_input_guardrail()
