from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .common import ErrorInfo, InvalidEnvelope, SchemaBase


def _require_non_empty(value: Any, field_name: str) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise PydanticCustomError("validation_error", f"{field_name} is required")
    return text


class PublishCommandRequest(SchemaBase):
    type: str = "publish_cmd"
    request_id: str
    mode: Any
    commands: Any = None
    payload: Any = None

    @field_validator("request_id", mode="before")
    @classmethod
    def validate_request_id(cls, value: Any) -> str:
        return _require_non_empty(value, "request_id")

    @model_validator(mode="after")
    def validate_publish_shape(self) -> "PublishCommandRequest":
        if self.mode not in {"semantic", "raw"}:
            raise PydanticCustomError("validation_error", "mode must be semantic or raw")
        if self.mode == "semantic" and not isinstance(self.commands, dict):
            raise PydanticCustomError(
                "validation_error",
                "commands must be an object for semantic mode",
            )
        if self.mode == "raw" and not isinstance(self.payload, dict):
            raise PydanticCustomError(
                "validation_error",
                "payload must be an object for raw mode",
            )
        return self


class ValidateCommandRequest(PublishCommandRequest):
    type: str | None = None


class SubscribeStateRequest(SchemaBase):
    type: str = "subscribe_state"
    rate_hz: float = 0.0
    sections: list[str] = Field(default_factory=lambda: ["motors", "imus", "positions"])
    names: dict[str, list[str]] = Field(default_factory=dict)


class SwitchPolicyRequest(SchemaBase):
    type: str = "switch_policy"
    request_id: str
    policy_name: str
    policy_context: str = ""

    @field_validator("request_id", mode="before")
    @classmethod
    def validate_request_id(cls, value: Any) -> str:
        return _require_non_empty(value, "request_id")

    @field_validator("policy_name", mode="before")
    @classmethod
    def validate_policy_name(cls, value: Any) -> str:
        return _require_non_empty(value, "policy_name")


class WalkVelocityVector(SchemaBase):
    vx: float
    vy: float
    vz: float


class StartRobotRequest(SchemaBase):
    type: str = "start_robot"
    request_id: str
    robot_name: str

    @field_validator("request_id", mode="before")
    @classmethod
    def validate_request_id(cls, value: Any) -> str:
        return _require_non_empty(value, "request_id")

    @field_validator("robot_name", mode="before")
    @classmethod
    def validate_robot_name(cls, value: Any) -> str:
        return _require_non_empty(value, "robot_name")


class StopRobotRequest(SchemaBase):
    type: str = "stop_robot"
    request_id: str
    robot_name: str

    @field_validator("request_id", mode="before")
    @classmethod
    def validate_request_id(cls, value: Any) -> str:
        return _require_non_empty(value, "request_id")

    @field_validator("robot_name", mode="before")
    @classmethod
    def validate_robot_name(cls, value: Any) -> str:
        return _require_non_empty(value, "robot_name")


class SetWalkVelocityRequest(SchemaBase):
    type: str = "set_walk_velocity"
    request_id: str
    mode: str = "once"
    velocity: Any = None
    vx: float | None = None
    vy: float | None = None
    vz: float | None = None

    @field_validator("request_id", mode="before")
    @classmethod
    def validate_request_id(cls, value: Any) -> str:
        return _require_non_empty(value, "request_id")

    @model_validator(mode="after")
    def ensure_velocity_source(self) -> "SetWalkVelocityRequest":
        if self.mode not in {"once", "hold"}:
            raise PydanticCustomError("validation_error", "mode must be once or hold")
        if self.velocity is not None:
            self.velocity = WalkVelocityVector.model_validate(self.velocity)
        if self.velocity is None and (self.vx is None or self.vy is None or self.vz is None):
            raise PydanticCustomError("validation_error", "velocity requires vx, vy, vz")
        return self


class ValidateCommandResponse(SchemaBase):
    status: str = "valid"
    request_id: str
    mode: str
    preview: dict[str, Any]


class ValidateCommandInvalidResponse(InvalidEnvelope):
    error: ErrorInfo


class CommandAck(SchemaBase):
    type: str = "cmd_ack"
    request_id: str
    status: str
    stamp: dict[str, Any] | None = None
    error: ErrorInfo | None = None


class PolicyAck(SchemaBase):
    type: str = "policy_ack"
    request_id: str
    status: str
    policy_name: str | None = None
    reply: int | None = None
    message: str | None = None
    queue_position: int | None = None
    current_policy: str | None = None
    pending_policy: str | None = None
    error: ErrorInfo | None = None


class WalkAck(SchemaBase):
    type: str = "walk_ack"
    request_id: str
    status: str
    mode: str
    hold_active: bool | None = None
    current_policy: str | None = None
    walk_velocity: dict[str, float] | None = None
    timeout_sec: float | None = None
    error: ErrorInfo | None = None


class RobotAck(SchemaBase):
    type: str = "robot_ack"
    request_id: str
    status: str
    robot_name: str | None = None
    error: ErrorInfo | None = None
