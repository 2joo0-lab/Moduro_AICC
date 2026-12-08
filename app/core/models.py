from langchain_ollama import ChatOllama
from app.core.settings import Settings
from app.services.errors import ServiceError

def make_model(settings: Settings) -> ChatOllama:
    # 객체를 구성하는 시점과 실제 API 호출 시점은 다르다.
    if not settings.llm_configured:
        raise ServiceError('LLM_UNAVAILABLE', 'not_configured')
    return ChatOllama(
        model=settings.llm_model,
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": settings.llm_timeout_seconds},
        num_predict=1200,
        reasoning=False,
    )
