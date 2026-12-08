from typing import Annotated

from pydantic import BaseModel, StringConstraints


class ChatAskRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]