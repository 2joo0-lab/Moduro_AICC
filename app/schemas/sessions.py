from pydantic import BaseModel


class SessionStatusResponse(BaseModel):
    valid: bool


class SessionSchemaCheckResult(BaseModel):
    write_scope: str
