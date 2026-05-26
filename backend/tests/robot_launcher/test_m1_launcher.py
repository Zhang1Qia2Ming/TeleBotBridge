"""Tests for robot_launcher.m1_launcher."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from telelink_bridge.robot_launcher import M1RobotLauncher
from telelink_bridge.shared.types import RobotLauncherSettings


@pytest.fixture
def launcher_config() -> RobotLauncherSettings:
    return RobotLauncherSettings(
        enabled=True,
        ros_ws_path="~/ros_ws",
        setup_bash_paths=["/opt/ros/humble/setup.bash", "~/ros_ws/install/setup.bash"],
        telebot_os_cmd="ros2 run telebot_os telebotOS",
        stand_cmd="ros2 run telebot_os service_call stand 1",
        sim_launch_cmd="ros2 launch robot_bringup sim.launch.py",
        startup_timeout_sec=15.0,
        telebot_os_ready_delay_sec=0.1,
        service_wait_timeout_sec=2.0,
    )


class FakeProcess:
    def __init__(self, returncode=None):
        self._returncode = returncode
        self.pid = 12345
        self.stdout = MagicMock()
        self.stdout.read.return_value = ""

    def poll(self):
        return self._returncode

    def wait(self, timeout=None):
        self._returncode = 0

    def terminate(self):
        pass

    def kill(self):
        pass


class TestM1RobotLauncher:
    def test_build_shell_prefix(self, launcher_config: RobotLauncherSettings):
        launcher = M1RobotLauncher(launcher_config)
        prefix = launcher._build_shell_prefix()
        assert ". /opt/ros/humble/setup.bash" in prefix
        assert "ros_ws/install/setup.bash" in prefix
        assert "cd " in prefix
        assert prefix.endswith(" && ")

    def test_get_status_idle(self, launcher_config: RobotLauncherSettings):
        launcher = M1RobotLauncher(launcher_config)
        status = launcher.get_status()
        assert status["enabled"] is True
        assert status["step1_running"] is False
        assert status["step2_ok"] is False
        assert status["step3_running"] is False
        assert status["error"] is None

    @patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.Popen")
    @patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.run")
    def test_start_sequence_success(self, mock_run, mock_popen, launcher_config: RobotLauncherSettings):
        mock_popen.return_value = FakeProcess(returncode=None)
        mock_run.return_value = MagicMock(returncode=0, stderr="")

        launcher = M1RobotLauncher(launcher_config)
        status = launcher.start()

        assert status["step1_running"] is True
        assert status["step2_ok"] is True
        assert status["step3_running"] is True
        assert status["error"] is None

        # Verify call order: Popen (telebotOS) -> run (stand) -> Popen (sim)
        assert mock_popen.call_count == 2
        assert mock_run.call_count == 1

        # Verify telebot_os command (bash -c "...")
        telebot_call = mock_popen.call_args_list[0]
        assert telebot_call[0][0][0] == "bash"
        assert telebot_call[0][0][1] == "-c"
        assert "ros2 run telebot_os telebotOS" in telebot_call[0][0][2]

        # Verify stand command
        stand_call = mock_run.call_args_list[0]
        assert stand_call[0][0][0] == "bash"
        assert stand_call[0][0][1] == "-c"
        assert "ros2 run telebot_os service_call stand 1" in stand_call[0][0][2]

        # Verify sim launch command
        sim_call = mock_popen.call_args_list[1]
        assert sim_call[0][0][0] == "bash"
        assert sim_call[0][0][1] == "-c"
        assert "ros2 launch robot_bringup sim.launch.py" in sim_call[0][0][2]

    @patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.Popen")
    @patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.run")
    def test_start_fails_when_stand_service_fails(self, mock_run, mock_popen, launcher_config: RobotLauncherSettings):
        mock_popen.return_value = FakeProcess(returncode=None)
        mock_run.return_value = MagicMock(returncode=1, stderr="service not available")

        launcher = M1RobotLauncher(launcher_config)
        with pytest.raises(RuntimeError, match="Stand service call failed"):
            launcher.start()

    @patch("telelink_bridge.robot_launcher.m1_launcher.subprocess.Popen")
    def test_start_fails_when_telebot_os_crashes(self, mock_popen, launcher_config: RobotLauncherSettings):
        mock_popen.return_value = FakeProcess(returncode=1)

        launcher = M1RobotLauncher(launcher_config)
        with pytest.raises(RuntimeError, match="telebotOS exited immediately"):
            launcher.start()

    @patch("telelink_bridge.robot_launcher.m1_launcher.os.killpg")
    @patch("telelink_bridge.robot_launcher.m1_launcher.os.getpgid")
    def test_stop_terminates_processes(self, mock_getpgid, mock_killpg, launcher_config: RobotLauncherSettings):
        mock_getpgid.return_value = 1000

        launcher = M1RobotLauncher(launcher_config)
        launcher._telebot_os_process = FakeProcess(returncode=None)
        launcher._sim_launch_process = FakeProcess(returncode=None)

        launcher.stop()

        assert mock_killpg.call_count == 2
