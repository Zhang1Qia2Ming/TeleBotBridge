from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

try:
    from mcap.writer import Writer as McapWriter
except Exception:  # pragma: no cover - optional dependency during tests
    McapWriter = None

from .models import ExportRecord, ObserveField, ObserveMessageEvent


class McapSink:
    def __init__(self, path: Path) -> None:
        if McapWriter is None:
            raise RuntimeError("mcap support is not installed")
        self._path = path
        self._handle = path.open("wb")
        self._writer = McapWriter(self._handle)
        self._writer.start(profile="telelink-observe")
        self._channels: dict[str, int] = {}
        self._lock = threading.Lock()

    def write(self, *, topic: str, type_name: str, qos_summary: str, received_ns: int, raw_bytes: bytes) -> None:
        with self._lock:
            channel_id = self._channels.get(topic)
            if channel_id is None:
                channel_id = self._writer.register_channel(
                    topic=topic,
                    message_encoding="cdr",
                    schema_id=0,
                    metadata={"ros_type": type_name, "qos_summary": qos_summary},
                )
                self._channels[topic] = channel_id
            self._writer.add_message(channel_id, log_time=received_ns, publish_time=received_ns, data=raw_bytes)

    def close(self) -> None:
        with self._lock:
            self._writer.finish()
            self._handle.close()


class AnalysisIndexWriter:
    def __init__(self, path: Path, *, flush_interval_ms: int) -> None:
        self._path = path
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=NORMAL")
        self._field_ids: dict[tuple[str, str], int] = {}
        self._flush_interval_ms = flush_interval_ms
        self._last_flush_ms = time.time() * 1000.0
        self._pending_rows = 0
        self._lock = threading.Lock()
        self._create_schema()

    def _create_schema(self) -> None:
        cursor = self._connection.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS fields (
                field_id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                field_path TEXT NOT NULL,
                value_kind TEXT NOT NULL,
                chartable INTEGER NOT NULL,
                UNIQUE(topic, field_path)
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS samples (
                field_id INTEGER NOT NULL,
                ts_ns INTEGER NOT NULL,
                value_real REAL NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS topic_stats (
                topic TEXT PRIMARY KEY,
                message_count INTEGER NOT NULL DEFAULT 0,
                dropped_count INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_samples_field_time ON samples(field_id, ts_ns)")
        self._connection.commit()

    def append_message(
        self,
        *,
        topic: str,
        extracted_fields: dict[str, tuple[ObserveField, float]],
        received_ns: int,
        dropped: bool = False,
    ) -> None:
        with self._lock:
            cursor = self._connection.cursor()
            cursor.execute(
                """
                INSERT INTO topic_stats(topic, message_count, dropped_count)
                VALUES(?, 1, ?)
                ON CONFLICT(topic) DO UPDATE SET
                  message_count = message_count + 1,
                  dropped_count = dropped_count + excluded.dropped_count
                """,
                (topic, 1 if dropped else 0),
            )
            for field_path, (field_spec, numeric_value) in extracted_fields.items():
                if not field_spec.chartable:
                    continue
                field_id = self._field_ids.get((topic, field_path))
                if field_id is None:
                    cursor.execute(
                        """
                        INSERT OR IGNORE INTO fields(topic, field_path, value_kind, chartable)
                        VALUES(?, ?, ?, ?)
                        """,
                        (topic, field_path, field_spec.value_kind, 1 if field_spec.chartable else 0),
                    )
                    cursor.execute(
                        "SELECT field_id FROM fields WHERE topic = ? AND field_path = ?",
                        (topic, field_path),
                    )
                    field_id = int(cursor.fetchone()[0])
                    self._field_ids[(topic, field_path)] = field_id
                cursor.execute(
                    "INSERT INTO samples(field_id, ts_ns, value_real) VALUES(?, ?, ?)",
                    (field_id, int(received_ns), float(numeric_value)),
                )
                self._pending_rows += 1
            self._flush_if_needed()

    def _flush_if_needed(self) -> None:
        now_ms = time.time() * 1000.0
        if self._pending_rows >= 1000 or now_ms - self._last_flush_ms >= self._flush_interval_ms:
            self._connection.commit()
            self._pending_rows = 0
            self._last_flush_ms = now_ms

    def close(self) -> None:
        with self._lock:
            self._connection.commit()
            self._connection.close()


@dataclass
class ActiveRecording:
    recording_id: str
    name: str
    session_dir: Path
    started_at_ns: int
    topics: list[str]
    notes: str
    sink: McapSink
    analysis: AnalysisIndexWriter
    type_names: dict[str, str]
    qos_summaries: dict[str, str]
    message_counts: dict[str, int] = field(default_factory=dict)
    dropped_counts: dict[str, int] = field(default_factory=dict)

    def append(
        self,
        *,
        event: ObserveMessageEvent,
        extracted_fields: dict[str, tuple[ObserveField, float]],
    ) -> None:
        dropped = event.raw_bytes is None
        self.message_counts[event.topic] = self.message_counts.get(event.topic, 0) + 1
        if dropped:
            self.dropped_counts[event.topic] = self.dropped_counts.get(event.topic, 0) + 1
        else:
            self.sink.write(
                topic=event.topic,
                type_name=self.type_names[event.topic],
                qos_summary=self.qos_summaries.get(event.topic, ""),
                received_ns=event.received_ns,
                raw_bytes=event.raw_bytes or b"",
            )
        self.analysis.append_message(
            topic=event.topic,
            extracted_fields=extracted_fields,
            received_ns=event.received_ns,
            dropped=dropped,
        )

    def close(self) -> None:
        self.analysis.close()
        self.sink.close()


__all__ = ["ActiveRecording", "AnalysisIndexWriter", "ExportRecord", "McapSink", "McapWriter"]
