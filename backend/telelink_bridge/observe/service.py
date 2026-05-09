from __future__ import annotations

import csv
import json
import logging
import shutil
import sqlite3
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from ..shared.exceptions import BridgeError, ValidationError
from ..shared.types import AppConfig
from .live_series_service import LiveSeriesService
from .models import ObserveField, ObserveMessageEvent, ObserveTopic, ObserveWarning
from .recording_query_service import RecordingQueryService
from .recording_service import RecordingService
from .runtime import ObserveRuntime, RclpyObserveRuntime
from .schema_introspection import build_field_catalog, downsample_points, extract_numeric_fields
from .storage import ActiveRecording, AnalysisIndexWriter, McapSink, McapWriter
from .topic_catalog_service import TopicCatalogService

LOGGER = logging.getLogger(__name__)
LIVE_WINDOW_CHOICES = {5, 15, 30, 60}


class ObserveService:
    def __init__(self, config: AppConfig, runtime: ObserveRuntime | None = None) -> None:
        self._config = config
        self._runtime = runtime or RclpyObserveRuntime(config)
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._storage_root = Path(config.observe.recordings_dir).expanduser()
        self._live_retention_ns = max(60, int(config.observe.default_live_window_sec)) * 1_000_000_000
        self._topics: dict[str, ObserveTopic] = {}
        self._topic_message_classes: dict[str, Any] = {}
        self._live_series: dict[tuple[str, str], deque[tuple[int, float]]] = {}
        self._client_watches: dict[str, dict[str, set[str]]] = {}
        self._runtime_topic_types: dict[str, str] = {}
        self._active_recording: ActiveRecording | None = None
        self._stop_event = threading.Event()
        self._poll_thread: threading.Thread | None = None
        self._topics_version = 0
        self._recording_version = 0
        self._warning_version = 0
        self._live_version = 0
        self._warnings: deque[ObserveWarning] = deque(maxlen=100)
        self._started = False

        self.topic_catalog = TopicCatalogService(self)
        self.live_series = LiveSeriesService(self)
        self.recordings = RecordingService(self)
        self.recording_queries = RecordingQueryService(self)

    def start(self) -> None:
        if not self._config.observe.enabled:
            return
        with self._lock:
            if self._started:
                return
            self._storage_root.mkdir(parents=True, exist_ok=True)
            self._runtime.start(self._handle_message)
            self.refresh_topics()
            self._stop_event.clear()
            self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._poll_thread.start()
            self._started = True

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            poll_thread = self._poll_thread
            self._poll_thread = None
        if poll_thread is not None:
            poll_thread.join(timeout=2.0)
        with self._lock:
            if self._active_recording is not None:
                self._finalize_recording_locked(status="interrupted")
            self._runtime.stop()
            self._runtime_topic_types = {}
            self._started = False

    def _poll_loop(self) -> None:
        interval = max(self._config.observe.discovery_poll_interval_sec, 0.5)
        while not self._stop_event.wait(interval):
            try:
                self.refresh_topics()
            except Exception:
                LOGGER.exception("Failed to refresh observe topics")

    def refresh_topics(self) -> None:
        snapshots = self._runtime.get_topics_snapshot()
        with self._condition:
            previous = {
                name: topic.to_dict() | {"fields": [field.to_dict() for field in topic.fields]}
                for name, topic in self._topics.items()
            }
            next_topics: dict[str, ObserveTopic] = {}
            for snapshot in snapshots:
                if len(snapshot.type_names) != 1:
                    next_topics[snapshot.name] = ObserveTopic(
                        name=snapshot.name,
                        type_name=None,
                        publisher_count=snapshot.publisher_count,
                        qos_summary=snapshot.qos_summary,
                        hidden=snapshot.hidden,
                        availability="unsupported_multitype",
                        schema_state="unavailable",
                        schema_reason="topic exposes multiple message types",
                    )
                    continue
                type_name = snapshot.type_names[0]
                fields = self._topics.get(snapshot.name, ObserveTopic("", None, 0, "", False, "", "")).fields
                availability = "ready"
                schema_state = "ready"
                schema_reason = None
                try:
                    message_cls = self._runtime.resolve_message_class(type_name)
                    self._topic_message_classes[type_name] = message_cls
                    if not fields:
                        fields = build_field_catalog(
                            type_name=type_name,
                            message_cls=message_cls,
                            resolve_message_class=self._runtime.resolve_message_class,
                            max_array_indexed_length=self._config.observe.max_array_indexed_length,
                        )
                    if any(field.sample_required for field in fields):
                        schema_state = "sample_required"
                except Exception as exc:
                    availability = "unavailable"
                    schema_state = "unavailable"
                    schema_reason = str(exc)
                    fields = []
                next_topics[snapshot.name] = ObserveTopic(
                    name=snapshot.name,
                    type_name=type_name,
                    publisher_count=snapshot.publisher_count,
                    qos_summary=snapshot.qos_summary,
                    hidden=snapshot.hidden,
                    availability=availability,
                    schema_state=schema_state,
                    schema_reason=schema_reason,
                    fields=fields,
                )
            current = {
                name: topic.to_dict() | {"fields": [field.to_dict() for field in topic.fields]}
                for name, topic in next_topics.items()
            }
            if current != previous:
                self._topics = next_topics
                self._bump_version_locked("topics")
            else:
                self._topics = next_topics
            self._reconcile_runtime_topics_locked()

    def get_status(self) -> dict[str, Any]:
        active = self.get_active_recording()
        return {
            "enabled": self._config.observe.enabled,
            "available": self._config.observe.enabled and self._runtime.is_available,
            "reason": None if self._runtime.is_available else self._runtime.availability_reason,
            "active_recording": active,
            "storage_root": str(self._storage_root),
            "graph_last_refresh_ns": str(time.time_ns()),
            "mcap_supported": McapWriter is not None,
        }

    def get_topics(self) -> list[dict[str, Any]]:
        with self._lock:
            return [topic.to_dict() for topic in sorted(self._topics.values(), key=lambda item: item.name)]

    def get_schema(self, topic_name: str) -> dict[str, Any]:
        with self._lock:
            topic = self._topics.get(topic_name)
            if topic is None:
                raise ValidationError(f"Unknown observe topic: {topic_name}")
            return {
                "topic": topic.name,
                "type": topic.type_name,
                "fields": [field.to_dict() for field in topic.fields],
            }

    def set_client_watch(self, client_id: str, watch: Any) -> None:
        with self._condition:
            self._client_watches[client_id] = self._normalize_client_watch(watch)
            self._reconcile_runtime_topics_locked()

    def clear_client_watch(self, client_id: str) -> None:
        with self._condition:
            self._client_watches.pop(client_id, None)
            self._reconcile_runtime_topics_locked()

    def get_versions(self) -> dict[str, int]:
        with self._lock:
            return {
                "topics": self._topics_version,
                "recording": self._recording_version,
                "warning": self._warning_version,
                "live": self._live_version,
            }

    def wait_for_change(
        self,
        previous_versions: dict[str, int],
        timeout: float | None = None,
    ) -> dict[str, int]:
        with self._condition:
            current = self.get_versions()
            if _has_version_change(current, previous_versions):
                return current
            self._condition.wait(timeout=timeout)
            return self.get_versions()

    def get_warnings_since(self, version: int) -> list[dict[str, Any]]:
        with self._lock:
            return [warning.to_dict() for warning in self._warnings if warning.version > version]

    def get_active_recording(self) -> dict[str, Any] | None:
        with self._lock:
            if self._active_recording is None:
                return None
            active = self._active_recording
            return {
                "recording_id": active.recording_id,
                "name": active.name,
                "status": "recording",
                "started_at_ns": str(active.started_at_ns),
                "topics": list(active.topics),
                "message_counts": dict(active.message_counts),
                "dropped_counts": dict(active.dropped_counts),
            }

    def get_live_series(
        self,
        *,
        watch: list[dict[str, Any]],
        window_sec: int,
        max_points_per_field: int,
        since_ns_by_selector: dict[str, int] | None = None,
    ) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
        window_sec = int(window_sec)
        if window_sec not in LIVE_WINDOW_CHOICES:
            raise ValidationError(f"window_sec must be one of {sorted(LIVE_WINDOW_CHOICES)}")
        now_ns = time.time_ns()
        origin_ns = max(now_ns - window_sec * 1_000_000_000, 0)
        series_payload: list[dict[str, Any]] = []
        cursors: dict[str, int] = {}
        with self._lock:
            for item in watch:
                topic_name = str(item.get("topic", "")).strip()
                fields = [str(field_name).strip() for field_name in item.get("fields", []) if str(field_name).strip()]
                topic = self._topics.get(topic_name)
                if topic is None:
                    continue
                field_map = {field.path: field for field in topic.fields}
                for field_name in fields:
                    selector = f"{topic_name}:{field_name}"
                    last_seen_ns = since_ns_by_selector.get(selector, 0) if since_ns_by_selector else 0
                    points = [
                        (timestamp_ns, value)
                        for timestamp_ns, value in self._live_series.get((topic_name, field_name), deque())
                        if timestamp_ns >= origin_ns and timestamp_ns > last_seen_ns
                    ]
                    if not points:
                        continue
                    reduced = downsample_points(points, max_points_per_field)
                    series_payload.append(
                        {
                            "topic": topic_name,
                            "field": field_name,
                            "value_kind": field_map.get(field_name, ObserveField(field_name, "float64", True)).value_kind,
                            "points": [
                                [round((timestamp_ns - origin_ns) / 1_000_000.0, 3), value]
                                for timestamp_ns, value in reduced
                            ],
                        }
                    )
                    cursors[selector] = points[-1][0]
        return str(origin_ns), series_payload, cursors

    def start_recording(self, *, name: str, topics: list[str], notes: str = "") -> dict[str, Any]:
        if not self._config.observe.enabled:
            raise BridgeError("Observe service is disabled", code="observe_unavailable")
        if not self._runtime.is_available:
            raise BridgeError(
                self._runtime.availability_reason or "Observe runtime is unavailable",
                code="observe_unavailable",
            )
        if McapWriter is None:
            raise BridgeError("Python package 'mcap' is required for recording", code="observe_unavailable")
        topic_names = [str(topic_name).strip() for topic_name in topics if str(topic_name).strip()]
        if not topic_names:
            raise ValidationError("Recording topics cannot be empty")
        if len(topic_names) > self._config.observe.max_topics_per_recording:
            raise ValidationError(
                f"Recording supports at most {self._config.observe.max_topics_per_recording} topics"
            )
        with self._condition:
            if self._active_recording is not None:
                raise BridgeError("An observe recording is already active", code="recording_conflict")
            invalid = []
            type_names: dict[str, str] = {}
            qos_summaries: dict[str, str] = {}
            for topic_name in topic_names:
                topic = self._topics.get(topic_name)
                if topic is None or topic.availability != "ready" or topic.type_name is None:
                    invalid.append(topic_name)
                    continue
                type_names[topic_name] = topic.type_name
                qos_summaries[topic_name] = topic.qos_summary
            if invalid:
                raise ValidationError(f"Recording topics are not ready: {', '.join(invalid)}")
            started_at_ns = time.time_ns()
            recording_id = (
                f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(started_at_ns / 1_000_000_000))}_"
                f"{uuid.uuid4().hex[:8]}"
            )
            session_dir = self._storage_root / recording_id
            session_dir.mkdir(parents=True, exist_ok=False)
            exports_dir = session_dir / "exports"
            exports_dir.mkdir()
            recording = ActiveRecording(
                recording_id=recording_id,
                name=name.strip() or recording_id,
                session_dir=session_dir,
                started_at_ns=started_at_ns,
                topics=sorted(set(topic_names)),
                notes=notes.strip(),
                sink=McapSink(session_dir / "recording.mcap"),
                analysis=AnalysisIndexWriter(
                    session_dir / "analysis.sqlite",
                    flush_interval_ms=self._config.observe.sqlite_flush_interval_ms,
                ),
                type_names=type_names,
                qos_summaries=qos_summaries,
            )
            self._active_recording = recording
            self._write_session_file_locked(status="recording")
            self._bump_version_locked("recording")
            self._reconcile_runtime_topics_locked()
            return self.get_active_recording() or {}

    def stop_recording(self) -> dict[str, Any]:
        with self._condition:
            if self._active_recording is None:
                raise BridgeError("No observe recording is active", code="recording_missing")
            return self._finalize_recording_locked(status="completed")

    def _finalize_recording_locked(self, *, status: str) -> dict[str, Any]:
        assert self._active_recording is not None
        recording = self._active_recording
        ended_at_ns = time.time_ns()
        recording.close()
        metadata = self._build_session_metadata(recording, status=status, ended_at_ns=ended_at_ns)
        with (recording.session_dir / "session.json").open("w", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2, ensure_ascii=False)
        self._active_recording = None
        self._bump_version_locked("recording")
        self._reconcile_runtime_topics_locked()
        return metadata

    def list_recordings(self) -> list[dict[str, Any]]:
        recordings: list[dict[str, Any]] = []
        if not self._storage_root.exists():
            return recordings
        for session_path in sorted(self._storage_root.glob("*/session.json"), reverse=True):
            with session_path.open("r", encoding="utf-8") as handle:
                recordings.append(json.load(handle))
        return recordings

    def get_recording(self, recording_id: str) -> dict[str, Any]:
        session_dir = self._storage_root / recording_id
        session_path = session_dir / "session.json"
        if not session_path.exists():
            raise ValidationError(f"Unknown recording: {recording_id}")
        with session_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def get_recording_fields(self, recording_id: str) -> list[dict[str, Any]]:
        session_dir = self._storage_root / recording_id
        db_path = session_dir / "analysis.sqlite"
        if not db_path.exists():
            raise ValidationError(f"Recording does not have analysis data: {recording_id}")
        connection = sqlite3.connect(db_path)
        try:
            cursor = connection.cursor()
            cursor.execute(
                """
                SELECT fields.topic, fields.field_path, fields.value_kind, COUNT(samples.ts_ns), MIN(samples.ts_ns), MAX(samples.ts_ns)
                FROM fields
                LEFT JOIN samples ON samples.field_id = fields.field_id
                GROUP BY fields.field_id
                ORDER BY fields.topic, fields.field_path
                """
            )
            session = self.get_recording(recording_id)
            origin_ns = int(session["started_at_ns"])
            return [
                {
                    "topic": topic,
                    "field": field_path,
                    "value_kind": value_kind,
                    "chartable": True,
                    "sample_count": int(sample_count or 0),
                    "first_offset_ms": round(((first_ts or origin_ns) - origin_ns) / 1_000_000.0, 3),
                    "last_offset_ms": round(((last_ts or origin_ns) - origin_ns) / 1_000_000.0, 3),
                }
                for topic, field_path, value_kind, sample_count, first_ts, last_ts in cursor.fetchall()
            ]
        finally:
            connection.close()

    def query_recording(
        self,
        *,
        recording_id: str,
        selectors: list[dict[str, Any]],
        start_ms: float,
        end_ms: float,
        max_points_per_series: int,
    ) -> dict[str, Any]:
        session = self.get_recording(recording_id)
        origin_ns = int(session["started_at_ns"])
        start_ns = origin_ns + int(float(start_ms) * 1_000_000.0)
        end_ns = origin_ns + int(float(end_ms) * 1_000_000.0)
        connection = sqlite3.connect(self._storage_root / recording_id / "analysis.sqlite")
        try:
            series_payload: list[dict[str, Any]] = []
            for selector in selectors:
                topic_name = str(selector.get("topic", "")).strip()
                field_name = str(selector.get("field", "")).strip()
                cursor = connection.cursor()
                cursor.execute(
                    """
                    SELECT fields.value_kind, samples.ts_ns, samples.value_real
                    FROM fields
                    JOIN samples ON samples.field_id = fields.field_id
                    WHERE fields.topic = ? AND fields.field_path = ? AND samples.ts_ns BETWEEN ? AND ?
                    ORDER BY samples.ts_ns
                    """,
                    (topic_name, field_name, start_ns, end_ns),
                )
                rows = cursor.fetchall()
                if not rows:
                    continue
                value_kind = rows[0][0]
                points = [(int(ts_ns), float(value_real)) for _, ts_ns, value_real in rows]
                reduced = downsample_points(points, max_points_per_series)
                series_payload.append(
                    {
                        "topic": topic_name,
                        "field": field_name,
                        "value_kind": value_kind,
                        "points": [
                            [round((timestamp_ns - origin_ns) / 1_000_000.0, 3), value]
                            for timestamp_ns, value in reduced
                        ],
                    }
                )
            return {"origin_ns": str(origin_ns), "series": series_payload}
        finally:
            connection.close()

    def create_csv_export(
        self,
        *,
        recording_id: str,
        selectors: list[dict[str, Any]],
        start_ms: float,
        end_ms: float,
    ) -> dict[str, Any]:
        session = self.get_recording(recording_id)
        origin_ns = int(session["started_at_ns"])
        start_ns = origin_ns + int(float(start_ms) * 1_000_000.0)
        end_ns = origin_ns + int(float(end_ms) * 1_000_000.0)
        session_dir = self._storage_root / recording_id
        exports_dir = session_dir / "exports"
        exports_dir.mkdir(exist_ok=True)
        export_id = uuid.uuid4().hex[:10]
        file_name = f"{export_id}.csv"
        file_path = exports_dir / file_name
        connection = sqlite3.connect(session_dir / "analysis.sqlite")
        try:
            selected_topics = sorted(
                {
                    topic_name
                    for selector in selectors
                    if (topic_name := str(selector.get("topic", "")).strip())
                }
            )
            if not selected_topics:
                raise ValidationError("CSV export selectors must include at least one topic")

            placeholders = ",".join(["?"] * len(selected_topics))
            catalog_cursor = connection.cursor()
            catalog_cursor.execute(
                f"""
                SELECT topic, field_path
                FROM fields
                WHERE chartable = 1 AND topic IN ({placeholders})
                ORDER BY topic, field_path
                """,
                selected_topics,
            )
            field_rows = [(str(topic), str(field_path)) for topic, field_path in catalog_cursor.fetchall()]
            column_labels = [self._to_plotjuggler_column_name(topic, field_path) for topic, field_path in field_rows]
            field_key_to_column = {
                (topic, field_path): self._to_plotjuggler_column_name(topic, field_path)
                for topic, field_path in field_rows
            }

            with file_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["__time", *column_labels])
                if field_rows:
                    sample_cursor = connection.cursor()
                    sample_cursor.execute(
                        f"""
                        SELECT fields.topic, fields.field_path, samples.ts_ns, samples.value_real
                        FROM fields
                        JOIN samples ON samples.field_id = fields.field_id
                        WHERE fields.chartable = 1
                          AND fields.topic IN ({placeholders})
                          AND samples.ts_ns BETWEEN ? AND ?
                        ORDER BY samples.ts_ns, fields.topic, fields.field_path
                        """,
                        [*selected_topics, start_ns, end_ns],
                    )

                    current_key: tuple[str, int] | None = None
                    current_values: dict[str, float] = {}
                    for topic_name, field_name, timestamp_ns, value_real in sample_cursor.fetchall():
                        row_key = (str(topic_name), int(timestamp_ns))
                        if current_key is None:
                            current_key = row_key
                        elif row_key != current_key:
                            row_time = f"{current_key[1] / 1_000_000_000.0:.6f}"
                            writer.writerow([row_time, *[current_values.get(column_name, "") for column_name in column_labels]])
                            current_key = row_key
                            current_values = {}
                        column_name = field_key_to_column.get((str(topic_name), str(field_name)))
                        if column_name is not None:
                            current_values[column_name] = float(value_real)
                    if current_key is not None:
                        row_time = f"{current_key[1] / 1_000_000_000.0:.6f}"
                        writer.writerow([row_time, *[current_values.get(column_name, "") for column_name in column_labels]])
        finally:
            connection.close()
        export_metadata = self._build_export_metadata(
            export_id=export_id,
            recording_id=recording_id,
            file_name=file_name,
            file_path=file_path,
        )
        metadata_path = exports_dir / f"{export_id}.json"
        with metadata_path.open("w", encoding="utf-8") as handle:
            json.dump(export_metadata | {"file_path": str(file_path)}, handle, indent=2)
        self._rewrite_recording_session(recording_id)
        return export_metadata

    def get_export(self, export_id: str) -> dict[str, Any]:
        for metadata_path in self._storage_root.glob(f"*/exports/{export_id}.json"):
            with metadata_path.open("r", encoding="utf-8") as handle:
                metadata = json.load(handle)
                return {
                    "export_id": metadata["export_id"],
                    "recording_id": metadata["recording_id"],
                    "status": metadata["status"],
                    "file_name": metadata["file_name"],
                    "size_bytes": metadata.get("size_bytes", 0),
                    "error": metadata.get("error"),
                }
        raise ValidationError(f"Unknown export: {export_id}")

    def get_export_download_path(self, export_id: str) -> Path:
        for metadata_path in self._storage_root.glob(f"*/exports/{export_id}.json"):
            with metadata_path.open("r", encoding="utf-8") as handle:
                metadata = json.load(handle)
                return Path(metadata["file_path"])
        raise ValidationError(f"Unknown export: {export_id}")

    def get_recording_download_path(self, recording_id: str) -> Path:
        path = self._storage_root / recording_id / "recording.mcap"
        if not path.exists():
            raise ValidationError(f"Unknown recording: {recording_id}")
        return path

    def delete_recording(self, recording_id: str) -> None:
        with self._lock:
            if self._active_recording is not None and self._active_recording.recording_id == recording_id:
                raise BridgeError("Active observe recording cannot be deleted", code="recording_conflict")
        session_dir = self._storage_root / recording_id
        if not session_dir.exists():
            raise ValidationError(f"Unknown recording: {recording_id}")
        shutil.rmtree(session_dir)

    def _rewrite_recording_session(self, recording_id: str) -> None:
        session = self.get_recording(recording_id)
        session_dir = self._storage_root / recording_id
        exports = list(session_dir.glob("exports/*.csv"))
        session["export_count"] = len(exports)
        with (session_dir / "session.json").open("w", encoding="utf-8") as handle:
            json.dump(session, handle, indent=2, ensure_ascii=False)

    def _reconcile_runtime_topics_locked(self) -> None:
        active_topics = set()
        for watch in self._client_watches.values():
            active_topics.update(watch.keys())
        if self._active_recording is not None:
            active_topics.update(self._active_recording.topics)
        topic_types = {
            topic_name: topic.type_name
            for topic_name, topic in self._topics.items()
            if topic_name in active_topics and topic.type_name is not None and topic.availability == "ready"
        }
        if topic_types == self._runtime_topic_types:
            return
        self._runtime.set_active_topics(topic_types)
        self._runtime_topic_types = dict(topic_types)

    def _normalize_client_watch(self, watch: Any) -> dict[str, set[str]]:
        if isinstance(watch, set):
            return {str(topic_name).strip(): set() for topic_name in watch if str(topic_name).strip()}
        if isinstance(watch, dict):
            normalized: dict[str, set[str]] = {}
            for topic_name, fields in watch.items():
                topic_key = str(topic_name).strip()
                if not topic_key:
                    continue
                normalized[topic_key] = {
                    str(field_name).strip()
                    for field_name in (fields or [])
                    if str(field_name).strip()
                }
            return normalized
        normalized: dict[str, set[str]] = {}
        for item in watch or []:
            if not isinstance(item, dict):
                continue
            topic_name = str(item.get("topic", "")).strip()
            if not topic_name:
                continue
            normalized.setdefault(topic_name, set()).update(
                str(field_name).strip()
                for field_name in item.get("fields", [])
                if str(field_name).strip()
            )
        return normalized

    def _get_requested_field_specs_locked(
        self,
        topic_name: str,
        field_specs: dict[str, ObserveField],
    ) -> dict[str, ObserveField]:
        requested_paths: set[str] = set()
        for watch in self._client_watches.values():
            requested_paths.update(watch.get(topic_name, set()))
        if self._active_recording is not None and topic_name in self._active_recording.topics:
            requested_paths.update(path for path, field in field_specs.items() if field.chartable)
        return {path: field_specs[path] for path in requested_paths if path in field_specs}

    def _handle_message(self, event: ObserveMessageEvent) -> None:
        with self._condition:
            topic = self._topics.get(event.topic)
            if topic is None:
                return
            message_obj = event.message_obj
            if message_obj is None and event.raw_bytes is not None and event.message_cls is not None:
                try:
                    from rclpy.serialization import deserialize_message

                    message_obj = deserialize_message(event.raw_bytes, event.message_cls)
                except Exception:
                    self._push_warning_locked(
                        code="deserialize_failed",
                        message=f"Failed to deserialize topic {event.topic}",
                        topic=event.topic,
                    )
            if message_obj is not None and any(field.sample_required for field in topic.fields):
                try:
                    topic.fields = build_field_catalog(
                        type_name=topic.type_name or "",
                        message_cls=event.message_cls or type(message_obj),
                        resolve_message_class=self._runtime.resolve_message_class,
                        max_array_indexed_length=self._config.observe.max_array_indexed_length,
                        sample=message_obj,
                    )
                    topic.schema_state = (
                        "ready" if not any(field.sample_required for field in topic.fields) else "sample_required"
                    )
                    self._bump_version_locked("topics")
                except Exception:
                    LOGGER.exception("Failed to rebuild sampled schema for %s", event.topic)
            extracted = {}
            field_specs = {field.path: field for field in topic.fields}
            requested_field_specs = self._get_requested_field_specs_locked(event.topic, field_specs)
            if message_obj is not None:
                try:
                    if requested_field_specs:
                        extracted = extract_numeric_fields(
                            message_obj=message_obj,
                            message_cls=event.message_cls or type(message_obj),
                            resolve_message_class=self._runtime.resolve_message_class,
                            max_array_indexed_length=self._config.observe.max_array_indexed_length,
                            field_specs=requested_field_specs,
                        )
                except Exception:
                    self._push_warning_locked(
                        code="extract_failed",
                        message=f"Failed to extract numeric fields for {event.topic}",
                        topic=event.topic,
                    )
            cutoff_ns = event.received_ns - self._live_retention_ns
            for field_name, (_, numeric_value) in extracted.items():
                key = (event.topic, field_name)
                series = self._live_series.setdefault(key, deque())
                series.append((event.received_ns, float(numeric_value)))
                while series and series[0][0] < cutoff_ns:
                    series.popleft()
            if extracted:
                self._bump_version_locked("live")
            if self._active_recording is not None and event.topic in self._active_recording.topics:
                self._active_recording.append(event=event, extracted_fields=extracted)
                self._write_session_file_locked(status="recording")

    def _push_warning_locked(self, *, code: str, message: str, topic: str | None = None) -> None:
        self._bump_version_locked("warning")
        self._warnings.append(
            ObserveWarning(version=self._warning_version, code=code, message=message, topic=topic)
        )

    def _bump_version_locked(self, version_name: str) -> int:
        if version_name == "topics":
            self._topics_version += 1
            value = self._topics_version
        elif version_name == "recording":
            self._recording_version += 1
            value = self._recording_version
        elif version_name == "warning":
            self._warning_version += 1
            value = self._warning_version
        elif version_name == "live":
            self._live_version += 1
            value = self._live_version
        else:
            raise ValueError(f"Unknown observe version name: {version_name}")
        self._condition.notify_all()
        return value

    def _write_session_file_locked(self, *, status: str) -> None:
        if self._active_recording is None:
            return
        payload = self._build_session_metadata(self._active_recording, status=status, ended_at_ns=None)
        with (self._active_recording.session_dir / "session.json").open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)

    def _build_session_metadata(
        self,
        recording: ActiveRecording,
        *,
        status: str,
        ended_at_ns: int | None,
    ) -> dict[str, Any]:
        exports_dir = recording.session_dir / "exports"
        total_size = sum(path.stat().st_size for path in recording.session_dir.rglob("*") if path.is_file())
        return {
            "recording_id": recording.recording_id,
            "name": recording.name,
            "status": status,
            "started_at_ns": str(recording.started_at_ns),
            "ended_at_ns": str(ended_at_ns) if ended_at_ns is not None else None,
            "duration_ms": round(((ended_at_ns or time.time_ns()) - recording.started_at_ns) / 1_000_000.0, 3),
            "topics": list(recording.topics),
            "topic_count": len(recording.topics),
            "message_counts": dict(recording.message_counts),
            "dropped_counts": dict(recording.dropped_counts),
            "size_bytes": total_size,
            "notes": recording.notes,
            "artifacts": {
                "mcap": "recording.mcap",
                "analysis": "analysis.sqlite",
            },
            "export_count": len(list(exports_dir.glob("*.csv"))),
        }

    def _build_export_metadata(
        self,
        *,
        export_id: str,
        recording_id: str,
        file_name: str,
        file_path: Path,
    ) -> dict[str, Any]:
        return {
            "export_id": export_id,
            "recording_id": recording_id,
            "status": "completed",
            "file_name": file_name,
            "size_bytes": file_path.stat().st_size,
            "error": None,
        }

    @staticmethod
    def _to_plotjuggler_column_name(topic_name: str, field_path: str) -> str:
        normalized_topic = topic_name if topic_name.startswith("/") else f"/{topic_name}"
        normalized_field = field_path.replace(".", "/").lstrip("/")
        return f"{normalized_topic}/{normalized_field}" if normalized_field else normalized_topic


def _has_version_change(current: dict[str, int], previous: dict[str, int]) -> bool:
    for key, value in current.items():
        if value > int(previous.get(key, 0)):
            return True
    return False
