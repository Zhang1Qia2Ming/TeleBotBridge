from __future__ import annotations

import copy
import threading
from typing import Any

from .models import CommandShadow, Subscription


class StateStore:
    """Thread-safe storage for the latest state snapshot and command shadow."""

    def __init__(self, initial_shadow: CommandShadow) -> None:
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._state_snapshot: dict[str, Any] | None = None
        self._state_version = 0
        self._command_shadow = copy.deepcopy(initial_shadow)

    def update_state(self, snapshot: dict[str, Any]) -> int:
        with self._condition:
            self._state_snapshot = copy.deepcopy(snapshot)
            self._state_version += 1
            self._condition.notify_all()
            return self._state_version

    def wait_for_state_change(self, previous_version: int, timeout: float | None = None) -> int:
        with self._condition:
            if self._state_version > previous_version:
                return self._state_version
            self._condition.wait(timeout=timeout)
            return self._state_version

    def set_command_shadow(self, shadow: CommandShadow) -> None:
        with self._lock:
            self._command_shadow = copy.deepcopy(shadow)

    def get_command_shadow(self) -> CommandShadow:
        with self._lock:
            return copy.deepcopy(self._command_shadow)

    def get_state_payload(self, subscription: Subscription, *, message_type: str) -> dict[str, Any]:
        with self._lock:
            if self._state_snapshot is None:
                return {
                    "type": message_type,
                    "available": False,
                    "stamp": None,
                    "motors": [],
                    "imus": [],
                    "positions": [],
                }

            filtered = {
                "type": message_type,
                "available": True,
                "stamp": copy.deepcopy(self._state_snapshot["stamp"]),
                "motors": [],
                "imus": [],
                "positions": [],
                "battery_percent": self._state_snapshot.get("battery_percent", 100.0),
            }
            names = subscription.names
            for section in ("motors", "imus", "positions"):
                if section not in subscription.sections:
                    continue
                allowed_names = names.get(section)
                values = self._state_snapshot.get(section, [])
                if allowed_names:
                    filtered[section] = [
                        copy.deepcopy(item) for item in values if item.get("name") in allowed_names
                    ]
                else:
                    filtered[section] = copy.deepcopy(values)
            return filtered

    @property
    def state_version(self) -> int:
        with self._lock:
            return self._state_version
