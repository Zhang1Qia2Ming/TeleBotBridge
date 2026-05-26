"""M1 Robot launcher for MuJoCo simulation.

Manages the 3-step sequential startup:
1. ros2 run telebot_os telebotOS   (long-running)
2. ros2 run telebot_os service_call stand 1  (one-shot)
3. ros2 launch robot_bringup sim.launch.py   (long-running)
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from ..shared.types import RobotLauncherSettings

LOGGER = logging.getLogger(__name__)


class M1RobotLauncher:
    """Launches the M1 robot stack in MuJoCo."""

    def __init__(self, config: RobotLauncherSettings) -> None:
        self._config = config
        self._telebot_os_process: subprocess.Popen | None = None
        self._sim_launch_process: subprocess.Popen | None = None
        self._step2_ok = False
        self._error: str | None = None

    def _build_shell_prefix(self) -> str:
        """Build the shell prefix that sources ROS2 environment and cd to workspace.

        Uses '.' instead of 'source' because /bin/sh (dash) does not support 'source'.
        """
        sources = " && ".join(
            f". {Path(p).expanduser()}" for p in self._config.setup_bash_paths
        )
        ws_path = Path(self._config.ros_ws_path).expanduser()
        return f"{sources} && cd {ws_path} && "

    def start(self) -> dict[str, Any]:
        """Execute the 3-step launch sequence.

        Returns:
            Status dict on success.

        Raises:
            RuntimeError: if any step fails.
        """
        self._error = None
        prefix = self._build_shell_prefix()

        # Step 1: Start telebotOS (long-running)
        LOGGER.info("Step 1/3: Starting telebotOS")
        cmd = f"{prefix}{self._config.telebot_os_cmd}"
        self._telebot_os_process = subprocess.Popen(
            ["bash", "-c", cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            preexec_fn=os.setsid,
        )

        # Wait for telebotOS to initialize
        delay = self._config.telebot_os_ready_delay_sec
        LOGGER.info("Waiting %.1f sec for telebotOS to initialize", delay)
        time.sleep(delay)

        if self._telebot_os_process.poll() is not None:
            stdout = self._telebot_os_process.stdout.read() if self._telebot_os_process.stdout else ""
            self._error = f"telebotOS exited immediately: {stdout.strip()[-500:]}"
            raise RuntimeError(self._error)

        # Step 2: Call stand service (one-shot, with retry)
        LOGGER.info("Step 2/3: Calling stand service")
        stand_cmd = f"{prefix}{self._config.stand_cmd}"
        step2_ok = False
        deadline = time.monotonic() + self._config.service_wait_timeout_sec
        last_stderr = ""
        while time.monotonic() < deadline:
            result = subprocess.run(
                ["bash", "-c", stand_cmd],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
            if result.returncode == 0:
                step2_ok = True
                break
            last_stderr = result.stderr.strip()[-500:] if result.stderr else ""
            LOGGER.warning("Stand service call failed (will retry): %s", last_stderr)
            time.sleep(1.0)

        if not step2_ok:
            self._error = f"Stand service call failed after retries: {last_stderr}"
            self.stop()
            raise RuntimeError(self._error)

        self._step2_ok = True

        # Step 3: Start sim launch (long-running)
        LOGGER.info("Step 3/3: Starting sim launch")
        sim_cmd = f"{prefix}{self._config.sim_launch_cmd}"
        self._sim_launch_process = subprocess.Popen(
            ["bash", "-c", sim_cmd],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            preexec_fn=os.setsid,
        )

        # Brief wait to confirm launch didn't immediately crash
        time.sleep(2.0)
        if self._sim_launch_process.poll() is not None:
            stdout = self._sim_launch_process.stdout.read() if self._sim_launch_process.stdout else ""
            self._error = f"Sim launch exited immediately: {stdout.strip()[-500:]}"
            self.stop()
            raise RuntimeError(self._error)

        LOGGER.info("M1 robot launch sequence completed successfully")
        return self.get_status()

    def stop(self) -> None:
        """Gracefully stop all managed processes."""
        LOGGER.info("Stopping M1 robot launcher processes")
        for name, proc in [
            ("sim_launch", self._sim_launch_process),
            ("telebot_os", self._telebot_os_process),
        ]:
            if proc is None:
                continue
            if proc.poll() is not None:
                continue
            try:
                pgid = os.getpgid(proc.pid)
                LOGGER.info("Terminating process group %s (pgid=%d)", name, pgid)
                os.killpg(pgid, signal.SIGTERM)
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                LOGGER.warning("Killing process group %s", name)
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=2.0)
            except ProcessLookupError:
                pass

    def get_status(self) -> dict[str, Any]:
        """Return current launcher status."""
        return {
            "enabled": self._config.enabled,
            "step1_running": (
                self._telebot_os_process is not None and self._telebot_os_process.poll() is None
            ),
            "step1_pid": (
                self._telebot_os_process.pid if self._telebot_os_process is not None else None
            ),
            "step2_ok": self._step2_ok,
            "step3_running": (
                self._sim_launch_process is not None and self._sim_launch_process.poll() is None
            ),
            "step3_pid": (
                self._sim_launch_process.pid if self._sim_launch_process is not None else None
            ),
            "error": self._error,
        }
