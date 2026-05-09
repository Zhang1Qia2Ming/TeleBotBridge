from __future__ import annotations

from array import array
import csv
import importlib.util
import io
import threading
import time

import pytest

from telelink_bridge.observe import (
    ObserveMessageEvent,
    ObserveRuntime,
    ObserveService,
    RuntimeTopicSnapshot,
    build_field_catalog,
    extract_numeric_fields,
)

FASTAPI_AVAILABLE = importlib.util.find_spec("fastapi") is not None
if FASTAPI_AVAILABLE:
    from fastapi.testclient import TestClient
else:
    TestClient = None


class FakeRosBridge:
    is_started = False

    def get_control_state(self):
        return {}

    def start(self) -> None:
        self.is_started = True

    def stop(self) -> None:
        self.is_started = False


class FakeVector3:
    __slots__ = ("x", "y", "z")
    _fields_and_field_types = {"x": "float64", "y": "float64", "z": "float64"}

    def __init__(self, x: float, y: float, z: float) -> None:
        self.x = x
        self.y = y
        self.z = z

    @classmethod
    def get_fields_and_field_types(cls):
        return dict(cls._fields_and_field_types)


class FakeObservation:
    __slots__ = ("temperature", "values", "flags", "orientation")
    _fields_and_field_types = {
        "temperature": "float64",
        "values": "float64[3]",
        "flags": "sequence<boolean>",
        "orientation": "test_msgs/msg/Vector3",
    }

    def __init__(self, temperature: float, values: list[float], flags: list[bool], orientation: FakeVector3) -> None:
        self.temperature = temperature
        self.values = values
        self.flags = flags
        self.orientation = orientation

    @classmethod
    def get_fields_and_field_types(cls):
        return dict(cls._fields_and_field_types)


class FakeFixedArrayMessage:
    __slots__ = ("orientation",)
    _fields_and_field_types = {"orientation": "float[4]"}

    def __init__(self) -> None:
        self.orientation = array("f", [0.0, 0.0, 0.0, 1.0])

    @classmethod
    def get_fields_and_field_types(cls):
        return dict(cls._fields_and_field_types)


class FakeAuxObservation:
    __slots__ = ("pressure", "mode")
    _fields_and_field_types = {"pressure": "float64", "mode": "int32"}

    def __init__(self, pressure: float, mode: int) -> None:
        self.pressure = pressure
        self.mode = mode

    @classmethod
    def get_fields_and_field_types(cls):
        return dict(cls._fields_and_field_types)


class FakeObserveRuntime(ObserveRuntime):
    def __init__(self) -> None:
        self._on_message = None
        self._active_topics: dict[str, str] = {}
        self._started = False
        self._snapshots = [
            RuntimeTopicSnapshot(
                name="/test/state",
                type_names=["test_msgs/msg/Observation"],
                publisher_count=1,
                qos_summary="depth=10",
                hidden=False,
            )
        ]

    def start(self, on_message) -> None:
        self._on_message = on_message
        self._started = True

    def stop(self) -> None:
        self._started = False

    def get_topics_snapshot(self) -> list[RuntimeTopicSnapshot]:
        return list(self._snapshots)

    def set_active_topics(self, topic_types: dict[str, str]) -> None:
        self._active_topics = dict(topic_types)

    def resolve_message_class(self, type_name: str):
        mapping = {
            "test_msgs/msg/Observation": FakeObservation,
            "test_msgs/msg/Vector3": FakeVector3,
        }
        return mapping[type_name]

    @property
    def is_available(self) -> bool:
        return True

    @property
    def availability_reason(self) -> str | None:
        return None

    def emit(self, topic: str, type_name: str, message_obj) -> None:
        if self._on_message is None:
            raise RuntimeError("runtime not started")
        self._on_message(
            ObserveMessageEvent(
                topic=topic,
                type_name=type_name,
                received_ns=time.time_ns(),
                raw_bytes=b"serialized-payload",
                message_obj=message_obj,
                message_cls=type(message_obj),
            )
        )


def _build_service(app_config):
    runtime = FakeObserveRuntime()
    service = ObserveService(app_config, runtime=runtime)
    service.start()
    return service, runtime


def _sample_message(index: int) -> FakeObservation:
    return FakeObservation(
        temperature=20.0 + index,
        values=[1.0 + index, 2.0 + index, 3.0 + index],
        flags=[index % 2 == 0, index % 2 == 1],
        orientation=FakeVector3(0.1 + index, 0.2 + index, 0.3 + index),
    )


def _sample_aux_message(index: int) -> FakeAuxObservation:
    return FakeAuxObservation(pressure=100.0 + index, mode=index)


class FakeObserveRuntimeWithAux(FakeObserveRuntime):
    def __init__(self) -> None:
        super().__init__()
        self._snapshots.append(
            RuntimeTopicSnapshot(
                name="/test/aux",
                type_names=["test_msgs/msg/AuxObservation"],
                publisher_count=1,
                qos_summary="depth=10",
                hidden=False,
            )
        )

    def resolve_message_class(self, type_name: str):
        if type_name == "test_msgs/msg/AuxObservation":
            return FakeAuxObservation
        return super().resolve_message_class(type_name)


def _build_service_with_aux(app_config):
    runtime = FakeObserveRuntimeWithAux()
    service = ObserveService(app_config, runtime=runtime)
    service.start()
    return service, runtime


def _receive_until_type(websocket, expected_type: str, *, limit: int = 12):
    for _ in range(limit):
        payload = websocket.receive_json()
        if payload["type"] == expected_type:
            return payload
    raise AssertionError(f"did not receive websocket message type {expected_type}")


def test_observe_service_builds_schema_and_live_series(app_config) -> None:
    service, runtime = _build_service(app_config)

    topics = service.get_topics()
    assert topics == [
        {
            "name": "/test/state",
            "type": "test_msgs/msg/Observation",
            "publisher_count": 1,
            "qos_summary": "depth=10",
            "hidden": False,
            "availability": "ready",
            "schema_state": "sample_required",
            "schema_reason": None,
        }
    ]

    initial_schema = service.get_schema("/test/state")
    assert any(item["path"] == "temperature" and item["chartable"] for item in initial_schema["fields"])
    assert any(item["path"] == "values[0]" for item in initial_schema["fields"])
    assert any(item["path"] == "flags[]" and item["sample_required"] for item in initial_schema["fields"])

    service.set_client_watch(
        "client-1",
        {
            "/test/state": {
                "temperature",
                "values[1]",
                "flags[0]",
                "orientation.z",
            }
        },
    )
    assert runtime._active_topics == {"/test/state": "test_msgs/msg/Observation"}

    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))

    sampled_schema = service.get_schema("/test/state")
    assert any(item["path"] == "flags[0]" for item in sampled_schema["fields"])
    assert any(item["path"] == "orientation.z" for item in sampled_schema["fields"])

    origin_ns, series, cursors = service.get_live_series(
        watch=[{"topic": "/test/state", "fields": ["temperature", "values[1]", "flags[0]", "orientation.z"]}],
        window_sec=30,
        max_points_per_field=1200,
        since_ns_by_selector={},
    )
    assert int(origin_ns) > 0
    assert len(series) == 4
    series_map = {(item["topic"], item["field"]): item["points"] for item in series}
    assert series_map[("/test/state", "temperature")][0][1] == 20.0
    assert series_map[("/test/state", "values[1]")][0][1] == 2.0
    assert series_map[("/test/state", "flags[0]")][0][1] == 1.0
    assert series_map[("/test/state", "orientation.z")][0][1] == 0.3
    assert any(key.endswith("temperature") and value > 0 for key, value in cursors.items())


def test_observe_service_topic_probe_skips_extraction_without_fields(app_config, monkeypatch) -> None:
    service, runtime = _build_service(app_config)
    extracted_calls = 0
    original_extract = extract_numeric_fields

    def counting_extract(*args, **kwargs):
        nonlocal extracted_calls
        extracted_calls += 1
        return original_extract(*args, **kwargs)

    monkeypatch.setattr("telelink_bridge.observe.service.extract_numeric_fields", counting_extract)

    service.topic_catalog.set_client_watch("client-1", [{"topic": "/test/state", "fields": []}])
    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))

    assert extracted_calls == 0


def test_observe_service_wait_for_change_wakes_on_live_update(app_config) -> None:
    service, runtime = _build_service(app_config)
    service.set_client_watch("client-1", {"/test/state": {"temperature"}})
    previous_versions = service.get_versions()

    worker = threading.Thread(
        target=lambda: (time.sleep(0.05), runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))),
        daemon=True,
    )
    worker.start()
    changed_versions = service.wait_for_change(previous_versions, timeout=1.0)
    worker.join(timeout=1.0)

    assert changed_versions["live"] > previous_versions["live"]


def test_extract_numeric_fields_supports_ros_fixed_array_values() -> None:
    message = FakeFixedArrayMessage()
    fields = build_field_catalog(
        type_name="test_msgs/msg/FixedArray",
        message_cls=FakeFixedArrayMessage,
        resolve_message_class=lambda type_name: None,
        max_array_indexed_length=32,
        sample=message,
    )
    field_specs = {field.path: field for field in fields}

    extracted = extract_numeric_fields(
        message_obj=message,
        message_cls=FakeFixedArrayMessage,
        resolve_message_class=lambda type_name: None,
        max_array_indexed_length=32,
        field_specs=field_specs,
    )

    assert extracted["orientation[0]"][1] == 0.0
    assert extracted["orientation[3]"][1] == 1.0


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_http_recording_query_export_download_and_delete(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    topics_response = client.get("/api/observe/topics")
    assert topics_response.status_code == 200
    assert topics_response.json()["topics"][0]["name"] == "/test/state"

    start_response = client.post(
        "/api/observe/recordings",
        json={"name": "Observe Session", "topics": ["/test/state"], "notes": "integration"},
    )
    assert start_response.status_code == 201
    recording_id = start_response.json()["recording_id"]

    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))
    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(1))

    stop_response = client.post(f"/api/observe/recordings/{recording_id}/stop")
    assert stop_response.status_code == 200
    assert stop_response.json()["status"] == "completed"

    detail_response = client.get(f"/api/observe/recordings/{recording_id}")
    assert detail_response.status_code == 200
    assert detail_response.json()["name"] == "Observe Session"

    fields_response = client.get(f"/api/observe/recordings/{recording_id}/fields")
    assert fields_response.status_code == 200
    assert any(item["field"] == "temperature" for item in fields_response.json()["fields"])

    query_response = client.post(
        f"/api/observe/recordings/{recording_id}/query",
        json={
            "selectors": [{"topic": "/test/state", "field": "temperature"}],
            "start_ms": 0,
            "end_ms": 60_000,
            "max_points_per_series": 10,
        },
    )
    assert query_response.status_code == 200
    assert len(query_response.json()["series"][0]["points"]) == 2

    export_response = client.post(
        f"/api/observe/recordings/{recording_id}/exports/csv",
        json={
            "selectors": [{"topic": "/test/state", "field": "temperature"}],
            "start_ms": 0,
            "end_ms": 60_000,
        },
    )
    assert export_response.status_code == 201
    export_id = export_response.json()["export_id"]

    export_detail = client.get(f"/api/observe/exports/{export_id}")
    assert export_detail.status_code == 200
    assert export_detail.json()["size_bytes"] > 0

    export_download = client.get(f"/api/observe/exports/{export_id}/download")
    assert export_download.status_code == 200
    reader = csv.DictReader(io.StringIO(export_download.text))
    assert reader.fieldnames is not None
    assert "__time" in reader.fieldnames
    assert "/test/state/temperature" in reader.fieldnames
    assert "/test/state/values[0]" in reader.fieldnames
    assert "offset_ms" not in reader.fieldnames
    rows = list(reader)
    assert len(rows) == 2
    assert all(row["__time"] and len(row["__time"].split(".")[-1]) == 6 for row in rows)
    assert all(row["/test/state/temperature"] != "" for row in rows)

    mcap_download = client.get(f"/api/observe/recordings/{recording_id}/download/mcap")
    assert mcap_download.status_code == 200
    assert mcap_download.content

    delete_response = client.delete(f"/api/observe/recordings/{recording_id}")
    assert delete_response.status_code == 200
    assert delete_response.json()["status"] == "deleted"


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_http_status_and_schema_use_expected_contract(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, _runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    status_response = client.get("/api/observe/status")
    assert status_response.status_code == 200
    assert status_response.json() == {
        "enabled": True,
        "available": True,
        "reason": None,
        "active_recording": None,
        "storage_root": app_config.observe.recordings_dir,
        "graph_last_refresh_ns": status_response.json()["graph_last_refresh_ns"],
        "mcap_supported": True,
    }

    schema_response = client.get("/api/observe/schema", params={"topic": "/test/state"})
    assert schema_response.status_code == 200
    assert schema_response.json()["topic"] == "/test/state"
    assert schema_response.json()["type"] == "test_msgs/msg/Observation"
    assert any(item["path"] == "temperature" for item in schema_response.json()["fields"])


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_http_invalid_payload_and_unknown_schema_return_standard_error(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, _runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    invalid_response = client.post(
        "/api/observe/recordings/test-recording/query",
        json=[],
    )
    assert invalid_response.status_code == 422
    assert invalid_response.json() == {
        "status": "error",
        "error": {"code": "validation_error", "message": "HTTP payload must be an object"},
    }

    schema_response = client.get("/api/observe/schema", params={"topic": "/missing"})
    assert schema_response.status_code == 422
    assert schema_response.json() == {
        "status": "error",
        "error": {"code": "validation_error", "message": "Unknown observe topic: /missing"},
    }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_http_export_rejects_empty_selectors(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    start_response = client.post(
        "/api/observe/recordings",
        json={"name": "Observe Session", "topics": ["/test/state"], "notes": "integration"},
    )
    assert start_response.status_code == 201
    recording_id = start_response.json()["recording_id"]

    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))
    stop_response = client.post(f"/api/observe/recordings/{recording_id}/stop")
    assert stop_response.status_code == 200

    export_response = client.post(
        f"/api/observe/recordings/{recording_id}/exports/csv",
        json={"selectors": [], "start_ms": 0, "end_ms": 60_000},
    )
    assert export_response.status_code == 422
    assert export_response.json() == {
        "status": "error",
        "error": {"code": "validation_error", "message": "CSV export selectors must include at least one topic"},
    }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_http_export_plotjuggler_wide_table_supports_multi_topic_sparse_rows(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, runtime = _build_service_with_aux(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    start_response = client.post(
        "/api/observe/recordings",
        json={"name": "Observe Session", "topics": ["/test/state", "/test/aux"], "notes": "integration"},
    )
    assert start_response.status_code == 201
    recording_id = start_response.json()["recording_id"]

    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))
    time.sleep(0.001)
    runtime.emit("/test/aux", "test_msgs/msg/AuxObservation", _sample_aux_message(0))
    time.sleep(0.001)
    runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(1))

    stop_response = client.post(f"/api/observe/recordings/{recording_id}/stop")
    assert stop_response.status_code == 200

    export_response = client.post(
        f"/api/observe/recordings/{recording_id}/exports/csv",
        json={
            "selectors": [
                {"topic": "/test/state", "field": "temperature"},
                {"topic": "/test/aux", "field": "pressure"},
            ],
            "start_ms": 0,
            "end_ms": 60_000,
        },
    )
    assert export_response.status_code == 201
    export_id = export_response.json()["export_id"]

    export_download = client.get(f"/api/observe/exports/{export_id}/download")
    assert export_download.status_code == 200
    reader = csv.DictReader(io.StringIO(export_download.text))
    assert reader.fieldnames is not None
    assert "__time" in reader.fieldnames
    assert "/test/state/temperature" in reader.fieldnames
    assert "/test/state/values[0]" in reader.fieldnames
    assert "/test/aux/pressure" in reader.fieldnames
    assert "/test/aux/mode" in reader.fieldnames

    rows = list(reader)
    assert len(rows) == 3
    assert all(row["__time"] and len(row["__time"].split(".")[-1]) == 6 for row in rows)

    state_rows = [row for row in rows if row["/test/state/temperature"] != ""]
    aux_rows = [row for row in rows if row["/test/aux/pressure"] != ""]
    assert len(state_rows) == 2
    assert len(aux_rows) == 1
    assert all(row["/test/aux/pressure"] == "" for row in state_rows)
    assert aux_rows[0]["/test/state/temperature"] == ""


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_websocket_snapshot_append_and_recording_state(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    with client.websocket_connect("/ws/observe") as websocket:
        hello = websocket.receive_json()
        assert hello["type"] == "observe_hello"
        assert hello["available"] is True

        websocket.send_json(
            {
                "type": "observe_watch",
                "window_sec": 30,
                "max_points_per_field": 1200,
                "watch": [{"topic": "/test/state", "fields": ["temperature"]}],
            }
        )
        snapshot = _receive_until_type(websocket, "observe_snapshot")
        assert snapshot["series"] == []

        start_response = client.post(
            "/api/observe/recordings",
            json={"name": "Live Observe", "topics": ["/test/state"]},
        )
        assert start_response.status_code == 201
        recording_state = _receive_until_type(websocket, "observe_recording_state")
        assert recording_state["active_recording"]["status"] == "recording"

        runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))
        append = _receive_until_type(websocket, "observe_append")
        assert append["series"][0]["field"] == "temperature"
        assert append["series"][0]["points"][0][1] == 20.0


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_websocket_accepts_topic_probe_without_fields(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    with client.websocket_connect("/ws/observe") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "observe_watch",
                "window_sec": 30,
                "max_points_per_field": 1200,
                "watch": [{"topic": "/test/state", "fields": []}],
            }
        )
        snapshot = _receive_until_type(websocket, "observe_snapshot")
        assert snapshot["series"] == []
        assert runtime._active_topics == {"/test/state": "test_msgs/msg/Observation"}


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_websocket_allows_schema_probe_without_fields(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    service, _runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    with client.websocket_connect("/ws/observe") as websocket:
        hello = websocket.receive_json()
        assert hello["type"] == "observe_hello"

        websocket.send_json(
            {
                "type": "observe_watch",
                "window_sec": 30,
                "max_points_per_field": 1200,
                "watch": [{"topic": "/test/state", "fields": []}],
            }
        )
        snapshot = _receive_until_type(websocket, "observe_snapshot")
        assert snapshot["series"] == []


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_observe_websocket_reuses_sender_task_across_watch_updates(app_config, monkeypatch) -> None:
    from telelink_bridge.bootstrap import create_app
    from telelink_bridge.api.ws import observe_ws as observe_ws_module

    service, runtime = _build_service(app_config)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=service,
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    original_create_task = observe_ws_module.asyncio.create_task
    sender_task_count = 0

    def counting_create_task(coro, *args, **kwargs):
        nonlocal sender_task_count
        if getattr(getattr(coro, "cr_code", None), "co_name", "") == "_observe_sender_loop":
            sender_task_count += 1
        return original_create_task(coro, *args, **kwargs)

    monkeypatch.setattr(observe_ws_module.asyncio, "create_task", counting_create_task)

    with client.websocket_connect("/ws/observe") as websocket:
        websocket.receive_json()
        for fields in (["temperature"], [], ["temperature", "values[0]"]):
            websocket.send_json(
                {
                    "type": "observe_watch",
                    "window_sec": 30,
                    "max_points_per_field": 1200,
                    "watch": [{"topic": "/test/state", "fields": fields}],
                }
            )
            snapshot = _receive_until_type(websocket, "observe_snapshot")
            assert snapshot["type"] == "observe_snapshot"

        runtime.emit("/test/state", "test_msgs/msg/Observation", _sample_message(0))
        append = _receive_until_type(websocket, "observe_append")
        assert append["series"]

    assert sender_task_count == 1
