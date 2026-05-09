from __future__ import annotations

import dataclasses
from typing import Any

from ..shared.types import AppConfig
from .command_adapter import CommandAdapter
from .ros_bridge import RosBridge


class ControlQueryService:
    def __init__(self, config: AppConfig, command_adapter: CommandAdapter, ros_bridge: RosBridge) -> None:
        self._config = config
        self._command_adapter = command_adapter
        self._ros_bridge = ros_bridge

    def get_control_state(self) -> dict[str, Any]:
        if hasattr(self._ros_bridge, "get_control_state"):
            return self._ros_bridge.get_control_state()
        return {}

    def get_config_meta(self) -> dict[str, Any]:
        return {
            "version": "1",
            "profile": {
                "selected": self._config.profile,
                "available": list(self._config.available_profiles),
            },
            "ros": {
                "system_state_topic": self._config.ros.system_state_topic,
                "system_cmd_topic": self._config.ros.system_cmd_topic,
            },
            "counts": {
                "motors": len(self._config.motors),
                "imus": len(self._config.imus),
                "positions": len(self._config.positions),
                "direct": len(self._config.direct),
            },
            "control": {
                "allowed_policies": list(self._config.control.allowed_policies),
                "walk_policies": list(self._config.control.walk_policies),
                "policy_aliases": dict(self._config.control.policy_aliases),
            },
            "motors": [
                {
                    "name": item.name,
                    "index": int(item.index),
                    "defaults": {field_name: float(value) for field_name, value in item.defaults.items()},
                    "limits": {
                        field_name: self._serialize_value_range(limit)
                        for field_name, limit in item.limits.items()
                    },
                }
                for item in self._config.motors
            ],
            "imus": [{"name": item.name, "index": int(item.index)} for item in self._config.imus],
            "positions": [
                {
                    "name": item.name,
                    "index": int(item.index),
                    "default": float(item.default),
                    "value_range": self._serialize_value_range(item.value_range),
                }
                for item in self._config.positions
            ],
            "direct": [
                {
                    "name": item.name,
                    "index": int(item.index),
                    "default": int(item.default),
                    "value_range": self._serialize_value_range(item.value_range),
                }
                for item in self._config.direct
            ],
            "templates": {"publish_cmd_raw": self._command_adapter.build_raw_publish_template()},
        }

    @staticmethod
    def _serialize_value_range(value_range: Any) -> dict[str, float | int | None]:
        if dataclasses.is_dataclass(value_range):
            raw = dataclasses.asdict(value_range)
            return {"min": raw.get("min"), "max": raw.get("max")}
        return {"min": getattr(value_range, "min", None), "max": getattr(value_range, "max", None)}
