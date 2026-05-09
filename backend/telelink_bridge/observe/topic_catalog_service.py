from __future__ import annotations

from typing import Any


class TopicCatalogService:
    def __init__(self, observe_service: Any) -> None:
        self._observe_service = observe_service

    def refresh_topics(self) -> None:
        self._observe_service.refresh_topics()

    def get_topics(self) -> list[dict[str, Any]]:
        return self._observe_service.get_topics()

    def get_schema(self, topic_name: str) -> dict[str, Any]:
        return self._observe_service.get_schema(topic_name)

    def set_client_watch(self, client_id: str, watch: Any) -> None:
        self._observe_service.set_client_watch(client_id, watch)

    def clear_client_watch(self, client_id: str) -> None:
        self._observe_service.clear_client_watch(client_id)

    def get_versions(self) -> dict[str, int]:
        return self._observe_service.get_versions()

    def get_warnings_since(self, version: int) -> list[dict[str, Any]]:
        return self._observe_service.get_warnings_since(version)
