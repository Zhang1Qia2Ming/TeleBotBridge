from __future__ import annotations

from pathlib import Path
from typing import Any


class RecordingQueryService:
    def __init__(self, observe_service: Any) -> None:
        self._observe_service = observe_service

    def list_recordings(self) -> list[dict[str, Any]]:
        return self._observe_service.list_recordings()

    def get_recording(self, recording_id: str) -> dict[str, Any]:
        return self._observe_service.get_recording(recording_id)

    def get_recording_fields(self, recording_id: str) -> list[dict[str, Any]]:
        return self._observe_service.get_recording_fields(recording_id)

    def query_recording(
        self,
        *,
        recording_id: str,
        selectors: list[dict[str, Any]],
        start_ms: float,
        end_ms: float,
        max_points_per_series: int,
    ) -> dict[str, Any]:
        return self._observe_service.query_recording(
            recording_id=recording_id,
            selectors=selectors,
            start_ms=start_ms,
            end_ms=end_ms,
            max_points_per_series=max_points_per_series,
        )

    def create_csv_export(
        self,
        *,
        recording_id: str,
        selectors: list[dict[str, Any]],
        start_ms: float,
        end_ms: float,
    ) -> dict[str, Any]:
        return self._observe_service.create_csv_export(
            recording_id=recording_id,
            selectors=selectors,
            start_ms=start_ms,
            end_ms=end_ms,
        )

    def get_export(self, export_id: str) -> dict[str, Any]:
        return self._observe_service.get_export(export_id)

    def get_export_download_path(self, export_id: str) -> Path:
        return self._observe_service.get_export_download_path(export_id)

    def get_recording_download_path(self, recording_id: str) -> Path:
        return self._observe_service.get_recording_download_path(recording_id)

    def delete_recording(self, recording_id: str) -> None:
        self._observe_service.delete_recording(recording_id)
