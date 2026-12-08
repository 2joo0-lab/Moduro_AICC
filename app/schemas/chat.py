from typing import Literal, Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints


Status = Literal['completed','insufficient_evidence','incomplete']


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Validation(Contract):
    citations_match_context: bool
    required_tools_observed: bool


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChatResponse(Contract):
    request_id: str
    status: Status
    answer: str
    validation: Validation
    latency_ms: float
