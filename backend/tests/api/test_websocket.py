from __future__ import annotations

import builtins
import importlib.util
import threading
from pathlib import Path
from time import sleep

import pytest

from telelink_bridge.control import CommandAdapter
from telelink_bridge.shared import ValidationError
from telelink_bridge.control import StateStore

FASTAPI_AVAILABLE = importlib.util.find_spec("fastapi") is not None
if FASTAPI_AVAILABLE:
    from fastapi.testclient import TestClient
else:
    TestClient = None


class FakeRosBridge:
    def __init__(self) -> None:
        self.is_started = True
        self.is_available = True
        self.availability_reason = None
        self.published = []
        self.current_policy = None
        self.pending_policy = None
        self.walk_mode = "idle"
        self.walk_hold_active = False
        self.walk_velocity = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
        self.next_switch_status = "accepted"

    def publish_shadow(self, shadow):
        self.published.append(shadow)
        return {"sec": 9, "nanosec": 10}

    def switch_policy(self, policy_name: str, policy_context: str = ""):
        if self.next_switch_status == "queued":
            self.pending_policy = policy_name
            self.next_switch_status = "accepted"
            return {
                "policy_name": policy_name,
                "reply": 256,
                "status": "queued",
                "queue_position": 1,
                "message": "policy request accepted",
            }
        self.current_policy = policy_name
        self.pending_policy = None
        if policy_name != "walk":
            self.walk_mode = "idle"
            self.walk_hold_active = False
            self.walk_velocity = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
        return {
            "policy_name": policy_name,
            "reply": 0,
            "status": "accepted",
            "queue_position": 0,
            "message": "policy request accepted",
        }

    def set_walk_velocity(self, vx: float, vy: float, vz: float, mode: str = "once"):
        if self.current_policy != "walk":
            raise ValidationError("walk velocity is only available when one of ['walk'] is active")
        self.walk_velocity = {"vx": float(vx), "vy": float(vy), "vz": float(vz)}
        if mode == "hold" and any(abs(value) > 0.0 for value in (vx, vy, vz)):
            self.walk_mode = "hold"
            self.walk_hold_active = True
        else:
            self.walk_mode = "idle"
            self.walk_hold_active = False
        response = {
            "current_policy": self.current_policy,
            "mode": mode,
            "hold_active": self.walk_hold_active,
            "walk_velocity": dict(self.walk_velocity),
        }
        if mode == "once":
            response["timeout_sec"] = 0.5
        return response

    def get_control_state(self):
        return {
            "current_policy": self.current_policy,
            "pending_policy": self.pending_policy,
            "walk_mode": self.walk_mode,
            "walk_hold_active": self.walk_hold_active,
            "walk_velocity": dict(self.walk_velocity),
            "walk_enabled": self.current_policy == "walk",
        }

    def start(self) -> None:
        self.is_started = True

    def stop(self) -> None:
        self.is_started = False


class FakeObserveService:
    def __init__(
        self,
        *,
        available: bool,
        storage_root: str,
        reason: str | None = None,
    ) -> None:
        self._status = {
            "enabled": True,
            "available": available,
            "reason": reason,
            "active_recording": None,
            "storage_root": storage_root,
            "graph_last_refresh_ns": "0",
            "mcap_supported": True,
        }

    def get_status(self):
        return dict(self._status)

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None


def _block_rclpy_import(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "rclpy" or name.startswith("rclpy."):
            raise ModuleNotFoundError("No module named 'rclpy'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_debug_page_is_served(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert "Telelink Debug Panel" in response.text

    alias_response = client.get("/debug")
    assert alias_response.status_code == 200
    assert "switch_policy" in alias_response.text


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_config_meta_returns_sorted_config_and_raw_template(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    client = TestClient(app)

    response = client.get("/config/meta")

    assert response.status_code == 200
    payload = response.json()
    assert payload["version"] == "1"
    assert payload["profile"] == {"selected": "default", "available": ["default"]}
    assert payload["ros"]["system_cmd_topic"] == "/systemcmd"
    assert payload["counts"] == {"motors": 2, "imus": 1, "positions": 1, "direct": 1}
    assert payload["motors"][0]["name"] == "joint_0"
    assert payload["motors"][1]["name"] == "joint_1"
    assert payload["positions"] == [
        {
            "name": "slider_0",
            "index": 0,
            "default": 0.0,
            "value_range": {"min": -1.0, "max": 1.0},
        }
    ]
    assert payload["direct"] == [
        {
            "name": "pump_enable",
            "index": 0,
            "default": 0,
            "value_range": {"min": 0, "max": 1},
        }
    ]
    assert len(payload["templates"]["publish_cmd_raw"]["payload"]["motor_cmds"]) == len(app_config.motors)


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_validate_command_returns_preview_without_publishing_or_mutating_shadow(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    before_preview = command_adapter.to_systemcmd_preview(store.get_command_shadow())

    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    app.state.store = store
    app.state.command_adapter = command_adapter
    client = TestClient(app)

    response = client.post(
        "/commands/validate",
        json={
            "type": "publish_cmd",
            "request_id": "cmd-validate-001",
            "mode": "raw",
            "payload": {
                "motor_cmds": [
                    {"position": 1.0, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5},
                    {"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 6.0, "kd": 0.6},
                ],
                "pos_cmds": [0.2],
                "direct_cmds": [1],
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "status": "valid",
        "request_id": "cmd-validate-001",
        "mode": "raw",
        "preview": {
            "stamp": "auto-filled by backend",
            "motor_cmds": [
                {"position": 1.0, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5},
                {"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 6.0, "kd": 0.6},
            ],
            "pos_cmds": [0.2],
            "direct_cmds": [1],
        },
    }
    assert bridge.published == []
    assert command_adapter.to_systemcmd_preview(store.get_command_shadow()) == before_preview


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_validate_command_returns_422_for_invalid_payload(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    response = client.post(
        "/commands/validate",
        json={
            "type": "publish_cmd",
            "request_id": "",
            "mode": "raw",
            "payload": {
                "motor_cmds": [{"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5}],
                "pos_cmds": [0.0],
                "direct_cmds": [0],
            },
        },
    )

    assert response.status_code == 422
    assert response.json() == {
        "status": "invalid",
        "request_id": "",
        "error": {"code": "validation_error", "message": "request_id is required"},
    }
    assert bridge.published == []


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_subscribe_and_publish(app_config, fake_state_message) -> None:
    from telelink_bridge.bootstrap import create_app

    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    store.update_state(
        {
            "stamp": {"sec": 1, "nanosec": 2},
            "motors": [
                {"name": "joint_0", "index": 0, "position": 0.1, "velocity": 0.2, "effort": 0.3, "temperature": 30},
                {"name": "joint_1", "index": 1, "position": 1.1, "velocity": 1.2, "effort": 1.3, "temperature": 31},
            ],
            "imus": [{"name": "base_imu", "index": 0}],
            "positions": [{"name": "slider_0", "index": 0, "value": 0.8}],
        }
    )

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    app.state.store = store
    app.state.command_adapter = command_adapter

    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        snapshot = websocket.receive_json()
        assert snapshot["type"] == "state_snapshot"
        assert snapshot["available"] is True

        websocket.send_json(
            {
                "type": "subscribe_state",
                "rate_hz": 0,
                "sections": ["motors"],
                "names": {"motors": ["joint_0"]},
            }
        )
        resub_snapshot = websocket.receive_json()
        assert resub_snapshot["motors"] == [
            {"name": "joint_0", "index": 0, "position": 0.1, "velocity": 0.2, "effort": 0.3, "temperature": 30}
        ]
        assert resub_snapshot["imus"] == []

        websocket.send_json(
            {
                "type": "publish_cmd",
                "request_id": "cmd-001",
                "mode": "semantic",
                "commands": {
                    "motors": [{"name": "joint_0", "position": 1.5, "kp": 10.0, "kd": 1.0}],
                    "positions": [{"name": "slider_0", "value": 0.1}],
                    "direct": [{"name": "pump_enable", "value": 1}],
                },
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "cmd_ack",
            "request_id": "cmd-001",
            "status": "published",
            "stamp": {"sec": 9, "nanosec": 10},
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_state_update_emits_after_store_change(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    store.update_state(
        {
            "stamp": {"sec": 1, "nanosec": 2},
            "motors": [
                {"name": "joint_0", "index": 0, "position": 0.1, "velocity": 0.2, "effort": 0.3, "temperature": 30},
                {"name": "joint_1", "index": 1, "position": 1.1, "velocity": 1.2, "effort": 1.3, "temperature": 31},
            ],
            "imus": [{"name": "base_imu", "index": 0}],
            "positions": [{"name": "slider_0", "index": 0, "value": 0.8}],
        }
    )

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    app.state.store = store
    app.state.command_adapter = command_adapter
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "subscribe_state",
                "rate_hz": 20,
                "sections": ["motors"],
                "names": {"motors": ["joint_0"]},
            }
        )
        websocket.receive_json()

        def publish_next_state() -> None:
            sleep(0.05)
            store.update_state(
                {
                    "stamp": {"sec": 2, "nanosec": 3},
                    "motors": [
                        {
                            "name": "joint_0",
                            "index": 0,
                            "position": 2.5,
                            "velocity": 0.0,
                            "effort": 0.1,
                            "temperature": 32,
                        },
                        {
                            "name": "joint_1",
                            "index": 1,
                            "position": 1.1,
                            "velocity": 1.2,
                            "effort": 1.3,
                            "temperature": 31,
                        },
                    ],
                    "imus": [{"name": "base_imu", "index": 0}],
                    "positions": [{"name": "slider_0", "index": 0, "value": 0.8}],
                }
            )

        worker = threading.Thread(target=publish_next_state, daemon=True)
        worker.start()
        update = websocket.receive_json()
        worker.join(timeout=1.0)

        assert update["type"] == "state_update"
        assert update["stamp"] == {"sec": 2, "nanosec": 3}
        assert update["motors"] == [
            {
                "name": "joint_0",
                "index": 0,
                "position": 2.5,
                "velocity": 0.0,
                "effort": 0.1,
                "temperature": 32,
            }
        ]
        assert update["imus"] == []


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_invalid_json_returns_error(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_text("{bad json")
        error = websocket.receive_json()
        assert error["type"] == "error"
        assert error["error"]["code"] == "validation_error"


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_unknown_message_type_returns_error(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json({"type": "unknown_message"})
        error = websocket.receive_json()
        assert error == {
            "type": "error",
            "error": {"code": "validation_error", "message": "Unknown message type: unknown_message"},
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_switch_policy_normalizes_alias(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "switch_policy",
                "request_id": "policy-001",
                "policy_name": "walk_new",
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "policy_ack",
            "request_id": "policy-001",
            "status": "accepted",
            "policy_name": "walk",
            "reply": 0,
            "message": "policy request accepted",
            "queue_position": 0,
            "current_policy": "walk",
            "pending_policy": None,
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_switch_policy_queued_reports_pending_policy(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.next_switch_status = "queued"
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "switch_policy",
                "request_id": "policy-002",
                "policy_name": "walk",
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "policy_ack",
            "request_id": "policy-002",
            "status": "queued",
            "policy_name": "walk",
            "reply": 256,
            "message": "policy request accepted",
            "queue_position": 1,
            "current_policy": None,
            "pending_policy": "walk",
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_set_walk_velocity_requires_walk_policy(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    app = create_app(config=app_config, ros_bridge=FakeRosBridge(), manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-001",
                "vx": 0.2,
                "vy": 0.0,
                "vz": 0.1,
            }
        )
        ack = websocket.receive_json()
        assert ack["type"] == "walk_ack"
        assert ack["request_id"] == "walk-001"
        assert ack["status"] == "error"
        assert ack["mode"] == "once"
        assert ack["error"]["code"] == "validation_error"


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_set_walk_velocity_succeeds_for_walk_policy(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.current_policy = "walk"
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-002",
                "velocity": {"vx": 0.2, "vy": 0.0, "vz": -0.1},
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "walk_ack",
            "request_id": "walk-002",
            "status": "accepted",
            "mode": "once",
            "hold_active": False,
            "current_policy": "walk",
            "walk_velocity": {"vx": 0.2, "vy": 0.0, "vz": -0.1},
            "timeout_sec": 0.5,
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_set_walk_velocity_hold_succeeds_for_walk_policy(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.current_policy = "walk"
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-003",
                "mode": "hold",
                "vx": 0.2,
                "vy": 0.0,
                "vz": 0.1,
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "walk_ack",
            "request_id": "walk-003",
            "status": "accepted",
            "mode": "hold",
            "hold_active": True,
            "current_policy": "walk",
            "walk_velocity": {"vx": 0.2, "vy": 0.0, "vz": 0.1},
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_set_walk_velocity_hold_zero_stops_hold(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.current_policy = "walk"
    bridge.walk_mode = "hold"
    bridge.walk_hold_active = True
    bridge.walk_velocity = {"vx": 0.2, "vy": 0.0, "vz": 0.1}
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-004",
                "mode": "hold",
                "vx": 0.0,
                "vy": 0.0,
                "vz": 0.0,
            }
        )
        ack = websocket.receive_json()
        assert ack == {
            "type": "walk_ack",
            "request_id": "walk-004",
            "status": "accepted",
            "mode": "hold",
            "hold_active": False,
            "current_policy": "walk",
            "walk_velocity": {"vx": 0.0, "vy": 0.0, "vz": 0.0},
        }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_healthz_reports_walk_control_state(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.current_policy = "walk"
    bridge.walk_mode = "hold"
    bridge.walk_hold_active = True
    bridge.walk_velocity = {"vx": 0.2, "vy": 0.0, "vz": -0.1}
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["control"] == {
        "current_policy": "walk",
        "pending_policy": None,
        "walk_mode": "hold",
        "walk_hold_active": True,
        "walk_velocity": {"vx": 0.2, "vy": 0.0, "vz": -0.1},
        "walk_enabled": True,
    }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_app_startup_survives_missing_rclpy(app_config, monkeypatch) -> None:
    from telelink_bridge.bootstrap import create_app

    _block_rclpy_import(monkeypatch)
    app = create_app(config=app_config)

    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["ros_bridge_started"] is False
    assert response.json()["ros_bridge_available"] is False
    assert response.json()["ros_bridge_reason"] == "No module named 'rclpy'"


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_readyz_reports_ready_when_dependencies_are_available(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    storage_root = Path(app_config.observe.recordings_dir)
    storage_root.mkdir(parents=True, exist_ok=True)
    app = create_app(
        config=app_config,
        ros_bridge=FakeRosBridge(),
        observe_service=FakeObserveService(available=True, storage_root=str(storage_root)),
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {
            "ros_bridge_started": True,
            "observe_available": True,
            "storage_writable": True,
            "native_connected": True,
        },
    }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_readyz_reports_not_ready_when_dependencies_fail(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    bridge.is_started = False
    missing_root = Path(app_config.observe.recordings_dir) / "missing"
    app = create_app(
        config=app_config,
        ros_bridge=bridge,
        observe_service=FakeObserveService(
            available=False,
            storage_root=str(missing_root),
            reason="runtime unavailable",
        ),
        manage_ros_bridge=False,
        manage_observe_service=False,
    )
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {
            "ros_bridge_started": False,
            "observe_available": False,
            "storage_writable": False,
            "native_connected": True,
        },
    }


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_start_robot_when_launcher_disabled(app_config) -> None:
    from telelink_bridge.bootstrap import create_app

    bridge = FakeRosBridge()
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)
    client = TestClient(app)

    with client.websocket_connect("/ws/robot") as websocket:
        websocket.receive_json()
        websocket.send_json(
            {
                "type": "start_robot",
                "request_id": "robot-001",
                "robot_name": "M1",
            }
        )
        ack = websocket.receive_json()
        assert ack["type"] == "robot_ack"
        assert ack["request_id"] == "robot-001"
        assert ack["status"] == "error"
        assert ack["robot_name"] == "M1"
        assert "launcher_not_configured" in ack["error"]["code"]


@pytest.mark.skipif(TestClient is None, reason="fastapi is not installed")
def test_websocket_start_robot_succeeds_when_launcher_enabled(app_config, monkeypatch) -> None:
    from unittest.mock import MagicMock, patch
    from telelink_bridge.bootstrap import create_app

    app_config.robot_launcher.enabled = True
    app_config.robot_launcher.telebot_os_ready_delay_sec = 0.01

    bridge = FakeRosBridge()
    app = create_app(config=app_config, ros_bridge=bridge, manage_ros_bridge=False)

    fake_status = {
        "enabled": True,
        "step1_running": True,
        "step1_pid": 12345,
        "step2_ok": True,
        "step3_running": True,
        "step3_pid": 12346,
        "error": None,
    }

    with patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.Popen") as mock_popen, \
         patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.run") as mock_run:
        mock_popen.return_value = MagicMock(pid=12345, poll=lambda: None, stdout=MagicMock())
        mock_run.return_value = MagicMock(returncode=0, stderr="")

        client = TestClient(app)
        with client.websocket_connect("/ws/robot") as websocket:
            websocket.receive_json()
            websocket.send_json(
                {
                    "type": "start_robot",
                    "request_id": "robot-002",
                    "robot_name": "M1",
                }
            )
            ack = websocket.receive_json()
            assert ack["type"] == "robot_ack"
            assert ack["request_id"] == "robot-002"
            assert ack["status"] == "accepted"
            assert ack["robot_name"] == "M1"
