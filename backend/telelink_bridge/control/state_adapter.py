from __future__ import annotations

from typing import Any

from ..shared.types import AppConfig


class StateAdapter:
    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def from_system_state(self, msg: Any) -> dict[str, Any]:
        motors: list[dict[str, Any]] = []
        for mapping in self._config.motors:
            if mapping.index >= len(msg.motor_states):
                continue
            item = msg.motor_states[mapping.index]
            motors.append(
                {
                    "name": mapping.name,
                    "index": mapping.index,
                    "position": float(item.position),
                    "velocity": float(item.velocity),
                    "effort": float(item.effort),
                    "temperature": int(item.temperature),
                }
            )

        imus: list[dict[str, Any]] = []
        for mapping in self._config.imus:
            if mapping.index >= len(msg.imu_states):
                continue
            item = msg.imu_states[mapping.index]
            imus.append(
                {
                    "name": mapping.name,
                    "index": mapping.index,
                    "orientation": [float(value) for value in item.orientation],
                    "angular_velocity": [float(value) for value in item.angular_velocity],
                    "linear_acceleration": [float(value) for value in item.linear_acceleration],
                    "rpy": [float(value) for value in item.rpy],
                }
            )

        positions: list[dict[str, Any]] = []
        for mapping in self._config.positions:
            if mapping.index >= len(msg.pos_states):
                continue
            positions.append(
                {
                    "name": mapping.name,
                    "index": mapping.index,
                    "value": float(msg.pos_states[mapping.index]),
                }
            )

        stamp = getattr(msg, "stamp", None)
        stamp_json = None if stamp is None else {"sec": int(stamp.sec), "nanosec": int(stamp.nanosec)}

        battery_percent = float(getattr(msg, "battery_percent", 100.0))

        return {
            "stamp": stamp_json,
            "motors": motors,
            "imus": imus,
            "positions": positions,
            "battery_percent": battery_percent,
        }
