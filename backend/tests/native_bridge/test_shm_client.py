"""Tests for native_bridge.shm_client.

These tests exercise the Python-side shared memory client against a real
C++ native process to verify the SHM protocol is correctly implemented on
both sides.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from telelink_bridge.native_bridge import ShmClient, ShmClientError

# Shared test SHM name (must not collide with production)
_TEST_SHM_NAME = "telelink_test_shm"
_TEST_SHM_SIZE = 4096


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
def native_proc(native_binary: Path):
    """Start the C++ native process, yield, then clean up."""
    # Clean up any stale SHM from previous crashed tests
    ShmClient.unlink(_TEST_SHM_NAME)

    proc = subprocess.Popen(
        [
            str(native_binary),
            "--shm-name", _TEST_SHM_NAME,
            "--shm-size", str(_TEST_SHM_SIZE),
            "--heartbeat-ms", "50",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    # Wait for SHM to appear
    deadline = time.monotonic() + 3.0
    client: ShmClient | None = None
    last_error = None
    while time.monotonic() < deadline:
        try:
            client = ShmClient(_TEST_SHM_NAME)
            client.connect()
            if client.ready:
                break
            client.close()
        except ShmClientError as exc:
            last_error = exc
            time.sleep(0.05)
    else:
        proc.kill()
        proc.wait(timeout=1.0)
        pytest.fail(f"Native process did not create ready SHM: {last_error}")

    yield proc, client

    # Teardown
    if client is not None:
        try:
            client.set_shutdown()
            client.close()
        except Exception:
            pass

    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1.0)

    ShmClient.unlink(_TEST_SHM_NAME)


class TestShmClientAgainstCpp:
    def test_header_magic_and_version(self, native_proc):
        _, client = native_proc
        assert client.magic == b"TELINK01"
        assert client.version == 1

    def test_segment_size(self, native_proc):
        _, client = native_proc
        assert client.segment_size == _TEST_SHM_SIZE

    def test_ready_flag_set(self, native_proc):
        _, client = native_proc
        assert client.ready is True
        assert client.shutdown is False
        assert client.error is False

    def test_heartbeat_increments(self, native_proc):
        _, client = native_proc
        hb0 = client.heartbeat_cpp
        time.sleep(0.15)  # ~3 heartbeats at 50ms
        hb1 = client.heartbeat_cpp
        assert hb1 > hb0
        assert hb1 - hb0 >= 2

    def test_shutdown_flag_triggers_cpp_exit(self, native_binary: Path):
        """Verify that setting SHUTDOWN flag causes C++ to exit gracefully."""
        ShmClient.unlink(_TEST_SHM_NAME)
        proc = subprocess.Popen(
            [
                str(native_binary),
                "--shm-name", _TEST_SHM_NAME,
                "--shm-size", str(_TEST_SHM_SIZE),
                "--heartbeat-ms", "50",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        # Wait for READY
        deadline = time.monotonic() + 3.0
        client: ShmClient | None = None
        while time.monotonic() < deadline:
            try:
                client = ShmClient(_TEST_SHM_NAME)
                client.connect()
                if client.ready:
                    break
                client.close()
            except ShmClientError:
                time.sleep(0.05)
        else:
            proc.kill()
            proc.wait()
            pytest.fail("C++ did not become ready")

        # Set shutdown
        client.set_shutdown()
        client.close()

        # C++ should exit gracefully within 1 second
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            pytest.fail("C++ did not exit after SHUTDOWN flag")

        assert proc.returncode == 0
        stdout = proc.stdout.read() if proc.stdout else ""
        assert "SHUTDOWN flag detected" in stdout

        ShmClient.unlink(_TEST_SHM_NAME)

    def test_connect_to_missing_shm_raises(self):
        ShmClient.unlink(_TEST_SHM_NAME)
        client = ShmClient(_TEST_SHM_NAME)
        with pytest.raises(ShmClientError, match="not found"):
            client.connect()

    def test_context_manager(self, native_proc):
        _, _ = native_proc
        with ShmClient(_TEST_SHM_NAME) as client:
            assert client.ready is True
            assert client.version == 1


class TestShmClientStandalone:
    """Tests that don't require a running C++ process."""

    def test_unlink_idempotent(self):
        # Should not raise even if SHM doesn't exist
        ShmClient.unlink("nonexistent_shm_for_test")

    def test_read_before_connect_raises(self):
        client = ShmClient(_TEST_SHM_NAME)
        with pytest.raises(ShmClientError, match="not connected"):
            _ = client.heartbeat_cpp
