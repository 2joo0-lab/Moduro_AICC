from typing import Literal

from pydantic import BaseModel, ConfigDict


Status = Literal['completed','insufficient_evidence','incomplete']


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Validation(Contract):
    citations_match_context: bool
    required_tools_observed: bool


class AskResponse(Contract):
    request_id: str
    status: Status
    answer: str
    validation: Validation
    latency_ms: float
