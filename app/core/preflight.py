"""/health는 DB와 LLM 설정을 확인한다."""
from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from app.core.settings import Settings
    from app.db.repository import Repository

from app.services.errors import ServiceError


class DatabaseStatus(TypedDict):
    db: str
    database: str


class HealthStatus(DatabaseStatus):
    llm: str
    llm_live_verified: bool


def preflight(settings: Settings, repo: Repository) -> HealthStatus:
    state = repo.preflight()
    if not settings.llm_configured:
        raise ServiceError('LLM_UNAVAILABLE', 'not_configured')
    return {**state, 'llm': 'configured', 'llm_live_verified': False}
