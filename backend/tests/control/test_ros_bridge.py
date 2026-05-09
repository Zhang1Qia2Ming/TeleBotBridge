from __future__ import annotations

import builtins

import pytest

from telelink_bridge.control import CommandAdapter, StateAdapter
from telelink_bridge.control import RosBridge
from telelink_bridge.control import StateStore
from telelink_bridge.shared import BridgeError


def _make_bridge(app_config) -> RosBridge:
    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    bridge = RosBridge(app_config, StateAdapter(app_config), store)
    bridge._started = True
    bridge._walk_publisher = object()
    bridge._float32_multi_array_cls = object
    return bridge


def _block_rclpy_import(monkeypatch) -> None:
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "rclpy" or name.startswith("rclpy."):
            raise ModuleNotFoundError("No module named 'rclpy'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def test_walk_velocity_once_publishes_immediately_without_hold(app_config) -> None:
    bridge = _make_bridge(app_config)
    bridge._current_policy = "walk"
    published: list[tuple[float, float, float]] = []
    bridge._publish_walk_velocity = lambda vx, vy, vz: published.append((vx, vy, vz))

    result = bridge.set_walk_velocity(0.2, 0.0, -0.1, "once")

    assert published == [(0.2, 0.0, -0.1)]
    assert result["mode"] == "once"
    assert result["hold_active"] is False
    assert result["timeout_sec"] == app_config.control.walk_command_timeout_sec
    assert bridge.get_control_state()["walk_mode"] == "idle"
    assert bridge.get_control_state()["walk_hold_active"] is False


def test_walk_velocity_hold_publishes_and_repeats_on_timer(app_config) -> None:
    bridge = _make_bridge(app_config)
    bridge._current_policy = "walk"
    published: list[tuple[float, float, float]] = []
    bridge._publish_walk_velocity = lambda vx, vy, vz: published.append((vx, vy, vz))

    result = bridge.set_walk_velocity(0.3, 0.1, 0.0, "hold")
    bridge._on_walk_timer()

    assert result["mode"] == "hold"
    assert result["hold_active"] is True
    assert published == [(0.3, 0.1, 0.0), (0.3, 0.1, 0.0)]
    assert bridge.get_control_state()["walk_mode"] == "hold"
    assert bridge.get_control_state()["walk_hold_active"] is True


def test_walk_velocity_hold_zero_stops_without_repeating(app_config) -> None:
    bridge = _make_bridge(app_config)
    bridge._current_policy = "walk"
    published: list[tuple[float, float, float]] = []
    bridge._publish_walk_velocity = lambda vx, vy, vz: published.append((vx, vy, vz))

    bridge.set_walk_velocity(0.3, 0.1, 0.0, "hold")
    published.clear()

    result = bridge.set_walk_velocity(0.0, 0.0, 0.0, "hold")
    bridge._on_walk_timer()

    assert result["mode"] == "hold"
    assert result["hold_active"] is False
    assert published == [(0.0, 0.0, 0.0)]
    assert bridge.get_control_state()["walk_mode"] == "idle"
    assert bridge.get_control_state()["walk_hold_active"] is False


def test_walk_idle_state_schedules_single_zero_publish(app_config) -> None:
    bridge = _make_bridge(app_config)
    published: list[tuple[float, float, float]] = []
    bridge._publish_walk_velocity = lambda vx, vy, vz: published.append((vx, vy, vz))

    with bridge._control_lock:
        bridge._current_policy = "default"
        bridge._walk_velocity = [0.3, 0.1, 0.0]
        bridge._walk_hold_active = True
        bridge._walk_mode = "hold"
        bridge._set_walk_idle_locked(publish_zero_once=True)

    bridge._on_walk_timer()
    bridge._on_walk_timer()

    assert published == [(0.0, 0.0, 0.0)]
    assert bridge.get_control_state()["walk_mode"] == "idle"
    assert bridge.get_control_state()["walk_hold_active"] is False


def test_start_marks_bridge_unavailable_when_rclpy_is_missing(app_config, monkeypatch) -> None:
    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    bridge = RosBridge(app_config, StateAdapter(app_config), store)
    _block_rclpy_import(monkeypatch)

    bridge.start()

    assert bridge.is_started is False
    assert bridge.is_available is False
    assert bridge.availability_reason == "No module named 'rclpy'"
    with pytest.raises(BridgeError, match="ROS bridge is unavailable: No module named 'rclpy'"):
        bridge.publish_shadow(command_adapter.build_initial_shadow())
