from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class SchemaBase(BaseModel):
    model_config = ConfigDict(extra="allow")

    def to_payload(self, *, exclude_none: bool = True) -> dict[str, Any]:
        return self.model_dump(exclude_none=exclude_none)


class ErrorInfo(SchemaBase):
    code: str
    message: str


class ErrorEnvelope(SchemaBase):
    status: str = "error"
    request_id: str | None = None
    error: ErrorInfo


class InvalidEnvelope(SchemaBase):
    status: str = "invalid"
    request_id: str = ""
    error: ErrorInfo


class WsErrorMessage(SchemaBase):
    type: str = "error"
    error: ErrorInfo
