from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from .common import SchemaBase


class ObserveSelector(SchemaBase):
    topic: str
    field: str


class StartRecordingRequest(SchemaBase):
    name: str = ""
    topics: list[str] = Field(default_factory=list)
    notes: str = ""


class RecordingQueryRequest(SchemaBase):
    selectors: list[ObserveSelector] = Field(default_factory=list)
    start_ms: float = 0
    end_ms: float = 0
    max_points_per_series: int | None = None


class RecordingExportRequest(SchemaBase):
    selectors: list[ObserveSelector] = Field(default_factory=list)
    start_ms: float = 0
    end_ms: float = 0


class ObserveWatchItem(SchemaBase):
    topic: str
    fields: list[str] = Field(default_factory=list)


class ObserveWatchRequest(SchemaBase):
    type: str = "observe_watch"
    watch: list[ObserveWatchItem] = Field(default_factory=list)
    window_sec: int = 30
    max_points_per_field: int = 1200

    @model_validator(mode="after")
    def validate_limits(self) -> "ObserveWatchRequest":
        if self.window_sec not in {5, 15, 30, 60}:
            raise PydanticCustomError(
                "validation_error",
                "observe window_sec must be one of 5, 15, 30, 60",
            )
        if self.max_points_per_field <= 0 or self.max_points_per_field > 2000:
            raise PydanticCustomError(
                "validation_error",
                "observe max_points_per_field must be within 1..2000",
            )
        return self


class ObserveHelloMessage(SchemaBase):
    type: str = "observe_hello"
    server_time_ns: str
    active_recording: dict[str, Any] | None = None
    available: bool
    reason: str | None = None


class ObserveSeriesItem(SchemaBase):
    topic: str
    field: str
    value_kind: str
    points: list[list[Any]] = Field(default_factory=list)


class ObserveSnapshotMessage(SchemaBase):
    type: str = "observe_snapshot"
    origin_ns: str
    series: list[ObserveSeriesItem | dict[str, Any]] = Field(default_factory=list)


class ObserveAppendMessage(SchemaBase):
    type: str = "observe_append"
    origin_ns: str
    series: list[ObserveSeriesItem | dict[str, Any]] = Field(default_factory=list)


class ObserveTopicsChangedMessage(SchemaBase):
    type: str = "observe_topics_changed"


class ObserveRecordingStateMessage(SchemaBase):
    type: str = "observe_recording_state"
    active_recording: dict[str, Any] | None = None


class ObserveWarningMessage(SchemaBase):
    type: str = "observe_warning"
    warning: dict[str, Any]


class ObserveFieldSchema(SchemaBase):
    path: str
    value_kind: str
    chartable: bool
    sample_required: bool = False
    virtual: bool = False
    reason: str | None = None


class ObserveTopicSummary(SchemaBase):
    name: str
    type: str | None = None
    publisher_count: int
    qos_summary: str
    hidden: bool
    availability: str
    schema_state: str
    schema_reason: str | None = None


class ObserveTopicsResponse(SchemaBase):
    topics: list[ObserveTopicSummary | dict[str, Any]] = Field(default_factory=list)


class ObserveSchemaResponse(SchemaBase):
    topic: str
    type: str | None = None
    fields: list[ObserveFieldSchema | dict[str, Any]] = Field(default_factory=list)


class RecordingMetadata(SchemaBase):
    recording_id: str
    name: str
    status: str
    started_at_ns: str
    ended_at_ns: str | None = None
    duration_ms: float | None = None
    topics: list[str] = Field(default_factory=list)
    topic_count: int | None = None
    message_counts: dict[str, int] = Field(default_factory=dict)
    dropped_counts: dict[str, int] = Field(default_factory=dict)
    size_bytes: int | None = None
    notes: str | None = None
    artifacts: dict[str, str] | None = None
    export_count: int | None = None


class ObserveStatusResponse(SchemaBase):
    enabled: bool
    available: bool
    reason: str | None = None
    active_recording: RecordingMetadata | dict[str, Any] | None = None
    storage_root: str
    graph_last_refresh_ns: str
    mcap_supported: bool


class RecordingsResponse(SchemaBase):
    recordings: list[RecordingMetadata | dict[str, Any]] = Field(default_factory=list)


class RecordingFieldInfo(SchemaBase):
    topic: str
    field: str
    value_kind: str
    chartable: bool
    sample_count: int
    first_offset_ms: float
    last_offset_ms: float


class RecordingFieldsResponse(SchemaBase):
    fields: list[RecordingFieldInfo | dict[str, Any]] = Field(default_factory=list)


class ObserveSeriesResponse(SchemaBase):
    origin_ns: str
    series: list[ObserveSeriesItem | dict[str, Any]] = Field(default_factory=list)


class ExportDetailResponse(SchemaBase):
    export_id: str
    recording_id: str
    status: str
    file_name: str
    size_bytes: int
    error: str | None = None


class DeleteRecordingResponse(SchemaBase):
    status: str = "deleted"
    recording_id: str
