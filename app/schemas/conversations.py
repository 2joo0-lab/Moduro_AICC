from typing import Annotated

from pydantic import BaseModel, StringConstraints


class ConversationTitleUpdate(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


ConversationResponse = dict[str, object]
ConversationListResponse = list[ConversationResponse]
