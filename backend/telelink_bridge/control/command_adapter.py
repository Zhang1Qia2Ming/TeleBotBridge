from __future__ import annotations

import copy
from typing import Any

from ..shared.exceptions import ValidationError
from ..shared.types import AppConfig
from .models import (
    CommandShadow,
    MotorCommandShadow,
    PublishCommand,
    PolicySwitchCommand,
    RobotStartCommand,
    Subscription,
    WalkVelocityCommand,
)


class CommandAdapter:
    MOTOR_FIELDS = ("position", "velocity", "effort", "kp", "kd")
    SECTIONS = {"motors", "imus", "positions"}

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._motor_by_name = {item.name: item for item in config.motors}
        self._position_by_name = {item.name: item for item in config.positions}
        self._direct_by_name = {item.name: item for item in config.direct}
        self._allowed_policies = set(config.control.allowed_policies)
        self._walk_policies = set(config.control.walk_policies)
        self._policy_aliases = dict(config.control.policy_aliases)
        self._allowed_robots = {"M1"}

    def build_initial_shadow(self) -> CommandShadow:
        return CommandShadow(
            motor_cmds=[
                MotorCommandShadow(
                    position=float(item.defaults.get("position", 0.0)),
                    velocity=float(item.defaults.get("velocity", 0.0)),
                    effort=float(item.defaults.get("effort", 0.0)),
                    kp=float(item.defaults.get("kp", 0.0)),
                    kd=float(item.defaults.get("kd", 0.0)),
                )
                for item in self._config.motors
            ],
            pos_cmds=[float(item.default) for item in self._config.positions],
            direct_cmds=[int(item.default) for item in self._config.direct],
        )

    def build_raw_publish_template(self) -> dict[str, Any]:
        shadow = self.build_initial_shadow()
        return {
            "type": "publish_cmd",
            "request_id": "",
            "mode": "raw",
            "payload": {
                "motor_cmds": [
                    {
                        "position": float(item.position),
                        "velocity": float(item.velocity),
                        "effort": float(item.effort),
                        "kp": float(item.kp),
                        "kd": float(item.kd),
                    }
                    for item in shadow.motor_cmds
                ],
                "pos_cmds": [float(value) for value in shadow.pos_cmds],
                "direct_cmds": [int(value) for value in shadow.direct_cmds],
            },
        }

    def to_systemcmd_preview(self, shadow: CommandShadow) -> dict[str, Any]:
        return {
            "stamp": "auto-filled by backend",
            "motor_cmds": [
                {
                    "position": float(item.position),
                    "velocity": float(item.velocity),
                    "effort": float(item.effort),
                    "kp": float(item.kp),
                    "kd": float(item.kd),
                }
                for item in shadow.motor_cmds
            ],
            "pos_cmds": [float(value) for value in shadow.pos_cmds],
            "direct_cmds": [int(value) for value in shadow.direct_cmds],
        }

    def parse_subscription(self, payload: dict[str, Any]) -> Subscription:
        rate_hz = float(payload.get("rate_hz", 0.0))
        if rate_hz < 0:
            raise ValidationError("rate_hz must be >= 0")

        sections_raw = payload.get("sections", ["motors", "imus", "positions"])
        if not isinstance(sections_raw, list) or not sections_raw:
            raise ValidationError("sections must be a non-empty list")
        sections = {str(item) for item in sections_raw}
        if not sections.issubset(self.SECTIONS):
            raise ValidationError(f"sections must be subset of {sorted(self.SECTIONS)}")

        names_raw = payload.get("names", {}) or {}
        if not isinstance(names_raw, dict):
            raise ValidationError("names must be an object")
        names: dict[str, set[str]] = {}
        for section, values in names_raw.items():
            if section not in self.SECTIONS:
                raise ValidationError(f"Unknown name filter section: {section}")
            if not isinstance(values, list):
                raise ValidationError(f"names.{section} must be a list")
            names[section] = {str(value) for value in values}

        return Subscription(rate_hz=rate_hz, sections=sections, names=names)

    def parse_policy_switch(self, payload: dict[str, Any]) -> PolicySwitchCommand:
        request_id = str(payload.get("request_id", "")).strip()
        if not request_id:
            raise ValidationError("request_id is required")

        raw_policy_name = str(payload.get("policy_name", "")).strip()
        if not raw_policy_name:
            raise ValidationError("policy_name is required")

        policy_name = self._policy_aliases.get(raw_policy_name, raw_policy_name)
        if self._allowed_policies and policy_name not in self._allowed_policies:
            allowed = ", ".join(sorted(self._allowed_policies))
            raise ValidationError(f"policy_name must be one of: {allowed}")

        return PolicySwitchCommand(
            request_id=request_id,
            policy_name=policy_name,
            policy_context=str(payload.get("policy_context", "")),
        )

    def parse_walk_velocity(self, payload: dict[str, Any]) -> WalkVelocityCommand:
        request_id = str(payload.get("request_id", "")).strip()
        if not request_id:
            raise ValidationError("request_id is required")

        mode = str(payload.get("mode", "once")).strip() or "once"
        if mode not in {"once", "hold"}:
            raise ValidationError("mode must be once or hold")

        source = payload.get("velocity")
        if source is None:
            source = payload
        if not isinstance(source, dict):
            raise ValidationError("velocity must be an object")

        missing = [field_name for field_name in ("vx", "vy", "vz") if field_name not in source]
        if missing:
            raise ValidationError(f"velocity requires fields: {', '.join(missing)}")

        return WalkVelocityCommand(
            request_id=request_id,
            mode=mode,
            vx=self._as_float(source["vx"], "vx"),
            vy=self._as_float(source["vy"], "vy"),
            vz=self._as_float(source["vz"], "vz"),
        )

    def is_walk_policy(self, policy_name: str | None) -> bool:
        return bool(policy_name) and policy_name in self._walk_policies

    def parse_start_robot(self, payload: dict[str, Any]) -> RobotStartCommand:
        request_id = str(payload.get("request_id", "")).strip()
        if not request_id:
            raise ValidationError("request_id is required")

        robot_name = str(payload.get("robot_name", "")).strip()
        if not robot_name:
            raise ValidationError("robot_name is required")

        if robot_name not in self._allowed_robots:
            allowed = ", ".join(sorted(self._allowed_robots))
            raise ValidationError(f"robot_name must be one of: {allowed}")

        return RobotStartCommand(
            request_id=request_id,
            robot_name=robot_name,
        )

    def parse_stop_robot(self, payload: dict[str, Any]) -> RobotStartCommand:
        return self.parse_start_robot(payload)

    def parse_publish_command(self, payload: dict[str, Any]) -> PublishCommand:
        mode = payload.get("mode")
        request_id = str(payload.get("request_id", "")).strip()
        if not request_id:
            raise ValidationError("request_id is required")
        if mode not in {"semantic", "raw"}:
            raise ValidationError("mode must be semantic or raw")

        if mode == "semantic":
            commands = payload.get("commands")
            if not isinstance(commands, dict):
                raise ValidationError("commands must be an object for semantic mode")
            return PublishCommand(request_id=request_id, mode=mode, commands=commands)

        raw_payload = payload.get("payload")
        if not isinstance(raw_payload, dict):
            raise ValidationError("payload must be an object for raw mode")
        return PublishCommand(request_id=request_id, mode=mode, payload=raw_payload)

    def apply_publish_command(self, command: PublishCommand, shadow: CommandShadow) -> CommandShadow:
        if command.mode == "semantic":
            return self._apply_semantic(command.commands or {}, shadow)
        return self._apply_raw(command.payload or {}, shadow)

    def apply_publish_request(self, payload: dict[str, Any], shadow: CommandShadow) -> CommandShadow:
        command = self.parse_publish_command(payload)
        return self.apply_publish_command(command, shadow)

    def _apply_semantic(self, commands: dict[str, Any], shadow: CommandShadow) -> CommandShadow:
        next_shadow = copy.deepcopy(shadow)

        for item in commands.get("motors", []) or []:
            if not isinstance(item, dict):
                raise ValidationError("commands.motors items must be objects")
            name = str(item.get("name", "")).strip()
            if not name:
                raise ValidationError("commands.motors item requires name")
            mapping = self._motor_by_name.get(name)
            if mapping is None:
                raise ValidationError(f"Unknown motor name: {name}")
            target = next_shadow.motor_cmds[mapping.index]
            for field_name in self.MOTOR_FIELDS:
                if field_name in item:
                    value = self._as_float(item[field_name], field_name)
                    self._validate_motor_limit(mapping, field_name, value)
                    setattr(target, field_name, value)

        for item in commands.get("positions", []) or []:
            if not isinstance(item, dict):
                raise ValidationError("commands.positions items must be objects")
            name = str(item.get("name", "")).strip()
            if not name:
                raise ValidationError("commands.positions item requires name")
            mapping = self._position_by_name.get(name)
            if mapping is None:
                raise ValidationError(f"Unknown position name: {name}")
            if "value" not in item:
                raise ValidationError(f"commands.positions item {name} requires value")
            value = self._as_float(item["value"], f"positions[{name}]")
            self._validate_scalar_limit(mapping.value_range, value, f"positions[{name}]")
            next_shadow.pos_cmds[mapping.index] = value

        for item in commands.get("direct", []) or []:
            if not isinstance(item, dict):
                raise ValidationError("commands.direct items must be objects")
            name = str(item.get("name", "")).strip()
            if not name:
                raise ValidationError("commands.direct item requires name")
            mapping = self._direct_by_name.get(name)
            if mapping is None:
                raise ValidationError(f"Unknown direct channel name: {name}")
            if "value" not in item:
                raise ValidationError(f"commands.direct item {name} requires value")
            value = self._as_uint16(item["value"], f"direct[{name}]")
            self._validate_scalar_limit(mapping.value_range, value, f"direct[{name}]")
            next_shadow.direct_cmds[mapping.index] = value

        return next_shadow

    def _apply_raw(self, payload: dict[str, Any], shadow: CommandShadow) -> CommandShadow:
        next_shadow = copy.deepcopy(shadow)
        motor_cmds = payload.get("motor_cmds", [])
        pos_cmds = payload.get("pos_cmds", [])
        direct_cmds = payload.get("direct_cmds", [])

        if not isinstance(motor_cmds, list) or not isinstance(pos_cmds, list) or not isinstance(direct_cmds, list):
            raise ValidationError("motor_cmds, pos_cmds and direct_cmds must be arrays")

        if len(motor_cmds) != len(self._config.motors):
            raise ValidationError("motor_cmds length must match configured motor count")
        if len(pos_cmds) != len(self._config.positions):
            raise ValidationError("pos_cmds length must match configured position count")
        if len(direct_cmds) != len(self._config.direct):
            raise ValidationError("direct_cmds length must match configured direct count")

        next_shadow.motor_cmds = []
        for index, item in enumerate(motor_cmds):
            if not isinstance(item, dict):
                raise ValidationError("motor_cmds items must be objects")
            mapping = self._config.motors[index]
            motor = MotorCommandShadow()
            for field_name in self.MOTOR_FIELDS:
                if field_name not in item:
                    raise ValidationError(f"motor_cmds[{index}] missing {field_name}")
                value = self._as_float(item[field_name], f"motor_cmds[{index}].{field_name}")
                self._validate_motor_limit(mapping, field_name, value)
                setattr(motor, field_name, value)
            next_shadow.motor_cmds.append(motor)

        next_shadow.pos_cmds = []
        for index, item in enumerate(pos_cmds):
            value = self._as_float(item, f"pos_cmds[{index}]")
            mapping = self._config.positions[index]
            self._validate_scalar_limit(mapping.value_range, value, f"pos_cmds[{index}]")
            next_shadow.pos_cmds.append(value)

        next_shadow.direct_cmds = []
        for index, item in enumerate(direct_cmds):
            value = self._as_uint16(item, f"direct_cmds[{index}]")
            mapping = self._config.direct[index]
            self._validate_scalar_limit(mapping.value_range, value, f"direct_cmds[{index}]")
            next_shadow.direct_cmds.append(value)

        return next_shadow

    def _validate_motor_limit(self, mapping: Any, field_name: str, value: float) -> None:
        limit = mapping.limits.get(field_name)
        if limit is None:
            return
        try:
            limit.validate(value, field_name)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def _validate_scalar_limit(self, value_range: Any, value: float | int, field_name: str) -> None:
        try:
            value_range.validate(value, field_name)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    def _as_float(self, value: Any, field_name: str) -> float:
        if isinstance(value, bool):
            raise ValidationError(f"{field_name} must be a number")
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{field_name} must be a number") from exc

    def _as_uint16(self, value: Any, field_name: str) -> int:
        if isinstance(value, bool):
            raise ValidationError(f"{field_name} must be a non-negative integer")
        try:
            int_value = int(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"{field_name} must be a non-negative integer") from exc
        if int_value < 0 or int_value > 65535:
            raise ValidationError(f"{field_name} must be between 0 and 65535")
        return int_value
