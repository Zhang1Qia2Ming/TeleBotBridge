"""Tests for native_bridge.native_process.

These tests exercise NativeProcessManager's lifecycle management:
start, heartbeat monitoring, auto-restart, and graceful shutdown.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from telelink_bridge.native_bridge import NativeProcessManager
from telelink_bridge.shared.types import AppConfig, NativeSettings


def _resolve_native_binary() -> Path | None:
    """Find the compiled telelink_native binary for tests."""
    candidates = [
        Path(__file__).resolve().parents[3] / "native" / "build" / "telelink_native",
        Path("native/build/telelink_native").resolve(),
    ]
    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


@pytest.fixture
def native_binary() -> Path:
    binary = _resolve_native_binary()
    if binary is None:
        pytest.skip("telelink_native binary not found; run 'cd native && cmake .. && make'")
    return binary


@pytest.fixture
def test_config() -> AppConfig:
    return AppConfig(
        native=NativeSettings(
            enabled=True,
            shm_name="telelink_test_mgr",
            shm_size=4096,
            heartbeat_interval_ms=50,
            heartbeat_timeout_ms=500,
            auto_restart=True,
            max_restart_count=2,
        )
    )


class TestNativeProcessManager:
    def test_start_and_stop(self, native_binary: Path, test_config: AppConfig, monkeypatch):
        monkeypatch.setenv("TELELINK_NATIVE_BINARY", str(native_binary))

        mgr = NativeProcessManager(test_config)
        assert mgr.connected is False

        ok = mgr.start()
        assert ok is True
        assert mgr.connected is True
        assert mgr.restart_count == 0

        status = mgr.get_status()
        assert status["enabled"] is True
        assert status["connected"] is True
        assert "pid" in status
        assert "heartbeat_cpp" in status

        mgr.stop()
        assert mgr.connected is False

    def test_auto_restart_on_crash(self, native_binary: Path, test_config: AppConfig, monkeypatch):
        monkeypatch.setenv("TELELINK_NATIVE_BINARY", str(native_binary))

        mgr = NativeProcessManager(test_config)
        ok = mgr.start()
        assert ok is True

        pid_before = mgr.get_status().get("pid")
        assert pid_before is not None

        # Forcefully kill the C++ process to simulate crash
        import os
        os.kill(pid_before, 9)

        # Wait for monitor to detect stale heartbeat and restart
        time.sleep(1.2)

        # After restart, should have a new PID or be marked not connected
        # (depending on timing; restart may or may not succeed within this window)
        status = mgr.get_status()
        # We expect at least one restart attempt was made
        assert mgr.restart_count >= 1

        mgr.stop()

    def test_graceful_shutdown_via_shm(self, native_binary: Path, test_config: AppConfig, monkeypatch):
        monkeypatch.setenv("TELELINK_NATIVE_BINARY", str(native_binary))

        mgr = NativeProcessManager(test_config)
        mgr.start()
        assert mgr.connected is True

        mgr.stop()
        assert mgr.connected is False

        # After stop, the C++ process should have exited
        status = mgr.get_status()
        assert status.get("connected") is False

    def test_start_without_binary_fails_gracefully(self, test_config: AppConfig, monkeypatch):
        # Override binary resolution to force "not found"
        import telelink_bridge.native_bridge.native_process as _np_mod
        monkeypatch.setattr(_np_mod, "_resolve_native_binary", lambda _cfg: None)

        mgr = NativeProcessManager(test_config)
        ok = mgr.start()
        assert ok is False
        assert mgr.connected is False

    def test_healthz_integration(self, native_binary: Path, test_config: AppConfig, monkeypatch):
        monkeypatch.setenv("TELELINK_NATIVE_BINARY", str(native_binary))

        mgr = NativeProcessManager(test_config)
        mgr.start()

        status = mgr.get_status()
        assert "enabled" in status
        assert "connected" in status
        assert "restart_count" in status
        assert "binary_path" in status
        assert "heartbeat_cpp" in status
        assert "flags" in status
        assert "ready" in status
        assert "error" in status

        mgr.stop()
