from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MotorCommandShadow:
    position: float = 0.0
    velocity: float = 0.0
    effort: float = 0.0
    kp: float = 0.0
    kd: float = 0.0


@dataclass
class CommandShadow:
    motor_cmds: list[MotorCommandShadow] = field(default_factory=list)
    pos_cmds: list[float] = field(default_factory=list)
    direct_cmds: list[int] = field(default_factory=list)


@dataclass
class Subscription:
    rate_hz: float = 0.0
    sections: set[str] = field(default_factory=lambda: {"motors", "imus", "positions"})
    names: dict[str, set[str]] = field(default_factory=dict)


@dataclass
class PublishCommand:
    request_id: str
    mode: str
    commands: dict[str, Any] | None = None
    payload: dict[str, Any] | None = None


@dataclass
class PolicySwitchCommand:
    request_id: str
    policy_name: str
    policy_context: str = ""


@dataclass
class WalkVelocityCommand:
    request_id: str
    mode: str
    vx: float
    vy: float
    vz: float


@dataclass
class RobotStartCommand:
    request_id: str
    robot_name: str
