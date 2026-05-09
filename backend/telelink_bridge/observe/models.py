from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ObserveField:
    path: str
    value_kind: str
    chartable: bool
    sample_required: bool = False
    virtual: bool = False
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "value_kind": self.value_kind,
            "chartable": self.chartable,
            "sample_required": self.sample_required,
            "virtual": self.virtual,
            "reason": self.reason,
        }


@dataclass
class ObserveTopic:
    name: str
    type_name: str | None
    publisher_count: int
    qos_summary: str
    hidden: bool
    availability: str
    schema_state: str
    fields: list[ObserveField] = field(default_factory=list)
    schema_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type_name,
            "publisher_count": self.publisher_count,
            "qos_summary": self.qos_summary,
            "hidden": self.hidden,
            "availability": self.availability,
            "schema_state": self.schema_state,
            "schema_reason": self.schema_reason,
        }


@dataclass
class RuntimeTopicSnapshot:
    name: str
    type_names: list[str]
    publisher_count: int
    qos_summary: str
    hidden: bool


@dataclass
class ObserveMessageEvent:
    topic: str
    type_name: str
    received_ns: int
    raw_bytes: bytes | None
    message_obj: Any | None
    message_cls: Any | None


@dataclass
class ObserveWarning:
    version: int
    code: str
    message: str
    topic: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = {"code": self.code, "message": self.message}
        if self.topic:
            payload["topic"] = self.topic
        return payload


@dataclass
class ExportRecord:
    export_id: str
    recording_id: str
    status: str
    file_name: str
    file_path: str
    size_bytes: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "export_id": self.export_id,
            "recording_id": self.recording_id,
            "status": self.status,
            "file_name": self.file_name,
            "size_bytes": self.size_bytes,
            "error": self.error,
        }
