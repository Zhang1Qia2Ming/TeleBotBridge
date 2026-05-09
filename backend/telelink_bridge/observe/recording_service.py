from __future__ import annotations

from typing import Any


class RecordingService:
    def __init__(self, observe_service: Any) -> None:
        self._observe_service = observe_service

    def get_active_recording(self) -> dict[str, Any] | None:
        return self._observe_service.get_active_recording()

    def start_recording(self, *, name: str, topics: list[str], notes: str = "") -> dict[str, Any]:
        return self._observe_service.start_recording(name=name, topics=topics, notes=notes)

    def stop_recording(self) -> dict[str, Any]:
        return self._observe_service.stop_recording()
