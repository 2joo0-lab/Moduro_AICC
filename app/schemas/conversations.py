from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, StringConstraints


# Requests #
class ConversationTitleUpdate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


# Response #
class ConversationListItem(BaseModel):
    id: UUID
    title: str | None

ConversationListResponse = list[ConversationListItem]
