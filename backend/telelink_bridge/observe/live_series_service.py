from __future__ import annotations

from typing import Any


class LiveSeriesService:
    def __init__(self, observe_service: Any) -> None:
        self._observe_service = observe_service

    def get_live_series(
        self,
        *,
        watch: list[dict[str, Any]],
        window_sec: int,
        max_points_per_field: int,
        since_ns_by_selector: dict[str, int] | None = None,
    ) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
        return self._observe_service.get_live_series(
            watch=watch,
            window_sec=window_sec,
            max_points_per_field=max_points_per_field,
            since_ns_by_selector=since_ns_by_selector,
        )
