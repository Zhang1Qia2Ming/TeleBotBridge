"""Native C++ subprocess manager.

Manages the lifecycle of the telelink_native C++ process:
- Locates the binary
- Starts it via subprocess
- Monitors heartbeat via shared memory
- Auto-restarts on failure (with backoff)
- Graceful shutdown on request
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from ..shared.types import AppConfig
from .shm_client import ShmClient, ShmClientError

LOGGER = logging.getLogger(__name__)

# Default heartbeat check interval (seconds)
_DEFAULT_HEARTBEAT_CHECK_INTERVAL = 0.1
# Default startup timeout (seconds)
_DEFAULT_STARTUP_TIMEOUT = 5.0
# Default shutdown wait timeout (seconds)
_DEFAULT_SHUTDOWN_TIMEOUT = 5.0
# Default auto-restart max count
_DEFAULT_MAX_RESTART = 3
# Default heartbeat timeout (seconds)
_DEFAULT_HEARTBEAT_TIMEOUT = 0.5


def _resolve_native_binary(config: AppConfig) -> Path | None:
    """Find the telelink_native binary.

    Search order:
    1. Config binary_path (if non-empty)
    2. TELELINK_NATIVE_BINARY env var
    3. native/build/telelink_native relative to backend root
    4. PATH lookup for 'telelink-native'
    """
    native_cfg = config.native

    # 1. Config
    if native_cfg.binary_path:
        p = Path(native_cfg.binary_path).expanduser()
        if p.exists() and p.is_file():
            return p.resolve()

    # 2. Environment variable
    env_path = os.getenv("TELELINK_NATIVE_BINARY", "").strip()
    if env_path:
        p = Path(env_path).expanduser()
        if p.exists() and p.is_file():
            return p.resolve()

    # 3. Auto-detect from package root
    # telelink_bridge/__file__ -> .../telelink_bridge/__init__.py
    # We need to go up to backend/ then to native/build/
    try:
        import telelink_bridge as _pkg
        pkg_dir = Path(_pkg.__file__).resolve().parent  # .../telelink_bridge
        backend_dir = pkg_dir.parent  # .../backend
        candidate = backend_dir.parent / "native" / "build" / "telelink_native"
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    except Exception:
        pass

    # Fallback: relative to current working directory
    candidate = Path("native/build/telelink_native").resolve()
    if candidate.exists() and candidate.is_file():
        return candidate

    # 4. PATH
    for search_dir in os.get_exec_path():
        candidate = Path(search_dir) / "telelink-native"
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()

    return None


class NativeProcessManager:
    """Manages the native C++ subprocess.

    Usage:
        mgr = NativeProcessManager(config)
        mgr.start()   # Blocks until C++ READY or timeout
        # ... application runs ...
        mgr.stop()    # Graceful shutdown
    """

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._process: subprocess.Popen[str] | None = None
        self._shm_client: ShmClient | None = None
        self._monitor_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._restart_count = 0
        self._last_heartbeat = 0
        self._connected = False
        self._binary_path: Path | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def restart_count(self) -> int:
        return self._restart_count

    def start(self) -> bool:
        """Start the native C++ process and wait for it to become ready.

        Returns:
            True if C++ process started and is ready.
            False if start failed and auto_restart/max_restart exhausted.
        """
        if self._process is not None:
            LOGGER.warning("Native process already started")
            return self._connected

        binary = _resolve_native_binary(self._config)
        if binary is None:
            LOGGER.error("Native binary not found. Searched config.binary_path, "
                         "TELELINK_NATIVE_BINARY env, native/build/telelink_native, PATH")
            return False

        self._binary_path = binary
        native_cfg = self._config.native

        # Clean up any stale shared memory from previous crashes
        ShmClient.unlink(native_cfg.shm_name)

        return self._try_start(binary, native_cfg)

    def _try_start(self, binary: Path, native_cfg: Any) -> bool:
        """Attempt a single start (may retry on failure)."""
        while self._restart_count <= native_cfg.max_restart_count:
            try:
                self._start_once(binary, native_cfg)
                self._connected = True
                self._restart_count = 0
                LOGGER.info("Native process ready (pid=%d)", self._process.pid if self._process else 0)
                return True
            except Exception as exc:
                self._restart_count += 1
                LOGGER.warning("Native process start failed (attempt %d/%d): %s",
                               self._restart_count, native_cfg.max_restart_count + 1, exc)
                self._cleanup_process()
                if not native_cfg.auto_restart:
                    break
                if self._restart_count > native_cfg.max_restart_count:
                    break
                time.sleep(0.5 * self._restart_count)  # Simple backoff

        LOGGER.error("Native process failed to start after %d attempts", self._restart_count)
        self._connected = False
        return False

    def _start_once(self, binary: Path, native_cfg: Any) -> None:
        """Start C++ process and wait for READY flag."""
        shm_name = native_cfg.shm_name
        shm_size = getattr(native_cfg, "shm_size", 4096)
        heartbeat_ms = getattr(native_cfg, "heartbeat_interval_ms", 50)

        cmd = [
            str(binary),
            "--shm-name", shm_name,
            "--shm-size", str(shm_size),
            "--heartbeat-ms", str(heartbeat_ms),
        ]

        LOGGER.info("Starting native process: %s", " ".join(cmd))
        self._process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        # Wait for shared memory to appear
        self._shm_client = ShmClient(shm_name)
        deadline = time.monotonic() + _DEFAULT_STARTUP_TIMEOUT
        last_error = None
        while time.monotonic() < deadline:
            try:
                self._shm_client.connect(validate=True)
                if self._shm_client.ready:
                    break
            except ShmClientError as exc:
                last_error = exc
                time.sleep(0.05)
            except Exception as exc:
                last_error = exc
                time.sleep(0.05)
        else:
            raise RuntimeError(f"Native process did not become ready: {last_error}")

        self._last_heartbeat = self._shm_client.heartbeat_cpp

        # Start monitor thread
        self._stop_event.clear()
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            name="native-monitor",
            daemon=True,
        )
        self._monitor_thread.start()

    def stop(self) -> None:
        """Gracefully stop the native C++ process."""
        LOGGER.info("Stopping native process...")
        self._stop_event.set()

        # Signal shutdown via shared memory
        if self._shm_client is not None:
            try:
                self._shm_client.set_shutdown()
            except Exception as exc:
                LOGGER.warning("Failed to set SHUTDOWN flag: %s", exc)

        # Wait for monitor thread
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=1.0)
            self._monitor_thread = None

        # Wait for process exit
        self._wait_for_exit()
        self._cleanup_process()
        self._connected = False
        LOGGER.info("Native process stopped")

    def _wait_for_exit(self) -> None:
        """Wait for the C++ process to exit gracefully."""
        if self._process is None:
            return
        try:
            self._process.wait(timeout=_DEFAULT_SHUTDOWN_TIMEOUT)
            return
        except subprocess.TimeoutExpired:
            LOGGER.warning("Native process did not exit gracefully, terminating...")
            self._process.terminate()
            try:
                self._process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                LOGGER.warning("Native process did not terminate, killing...")
                self._process.kill()
                self._process.wait(timeout=2.0)

    def _cleanup_process(self) -> None:
        """Clean up process and shared memory resources."""
        if self._shm_client is not None:
            try:
                self._shm_client.close()
            except Exception:
                pass
            self._shm_client = None

        if self._process is not None:
            if self._process.poll() is None:
                try:
                    self._process.kill()
                    self._process.wait(timeout=1.0)
                except Exception:
                    pass
            self._process = None

        # Clean up stale shared memory
        if self._config is not None:
            ShmClient.unlink(self._config.native.shm_name)

    def _monitor_loop(self) -> None:
        """Background thread: monitor C++ heartbeat."""
        native_cfg = self._config.native
        heartbeat_timeout = native_cfg.heartbeat_timeout_ms / 1000.0
        check_interval = min(_DEFAULT_HEARTBEAT_CHECK_INTERVAL, heartbeat_timeout / 3)

        while not self._stop_event.is_set():
            time.sleep(check_interval)

            if self._shm_client is None:
                continue

            try:
                current_hb = self._shm_client.heartbeat_cpp
            except Exception as exc:
                LOGGER.warning("Failed to read heartbeat: %s", exc)
                current_hb = self._last_heartbeat

            if current_hb == self._last_heartbeat:
                LOGGER.warning("Native heartbeat stalled (last=%d)", self._last_heartbeat)
                if native_cfg.auto_restart and self._restart_count < native_cfg.max_restart_count:
                    LOGGER.info("Attempting native process restart...")
                    self._restart_count += 1
                    self._cleanup_process()
                    if self._binary_path is not None:
                        try:
                            self._start_once(self._binary_path, native_cfg)
                            self._last_heartbeat = self._shm_client.heartbeat_cpp
                            LOGGER.info("Native process restarted successfully")
                            continue
                        except Exception as exc:
                            LOGGER.error("Native restart failed: %s", exc)
                            self._cleanup_process()
                self._connected = False
                break

            self._last_heartbeat = current_hb

    def get_status(self) -> dict[str, Any]:
        """Return current native process status for health checks."""
        status: dict[str, Any] = {
            "enabled": self._config.native.enabled,
            "connected": self._connected,
            "restart_count": self._restart_count,
        }

        if self._process is not None:
            status["pid"] = self._process.pid
            status["returncode"] = self._process.poll()

        if self._shm_client is not None and self._connected:
            try:
                status["heartbeat_cpp"] = self._shm_client.heartbeat_cpp
                status["heartbeat_py"] = self._shm_client.heartbeat_py
                status["flags"] = self._shm_client.flags
                status["ready"] = self._shm_client.ready
                status["error"] = self._shm_client.error
            except Exception as exc:
                status["shm_error"] = str(exc)

        if self._binary_path is not None:
            status["binary_path"] = str(self._binary_path)

        return status
