from typing import Annotated
from uuid import UUID
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, StringConstraints


class ConversationChannel(StrEnum):
    TEXT = 'TEXT'
    VOICE = 'VOICE'
    PHONE = 'PHONE'


class ConversationStatus(StrEnum):
    ACTIVE = 'ACTIVE'
    WAITING = 'WAITING'
    TRANSFERRED = 'TRANSFERRED'
    COMPLETED = 'COMPLETED'
    ABANDONED = 'ABANDONED'
    FAILED = 'FAILED'


# Requests #
class ConversationTitleUpdate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# Response #
class ConversationListItem(BaseModel):
    id: UUID
    title: str | None


ConversationListResponse = list[ConversationListItem]


class ConversationDetailItem(BaseModel):
    id: UUID
    title: str | None
    channel: ConversationChannel
    status: ConversationStatus
    summary: str | None
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None
    deleted_at: datetime | None
