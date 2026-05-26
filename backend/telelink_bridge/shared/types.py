from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ValueRange:
    min: float | int | None = None
    max: float | int | None = None

    def validate(self, value: float | int, field_name: str) -> None:
        if self.min is not None and value < self.min:
            raise ValueError(f"{field_name} must be >= {self.min}, got {value}")
        if self.max is not None and value > self.max:
            raise ValueError(f"{field_name} must be <= {self.max}, got {value}")


@dataclass
class MotorMapping:
    name: str
    index: int
    defaults: dict[str, float] = field(default_factory=dict)
    limits: dict[str, ValueRange] = field(default_factory=dict)


@dataclass
class ImuMapping:
    name: str
    index: int


@dataclass
class ScalarChannelMapping:
    name: str
    index: int
    default: float | int = 0
    value_range: ValueRange = field(default_factory=ValueRange)


@dataclass
class RosSettings:
    node_name: str = "telelink_bridge"
    system_state_topic: str = "/systemstate"
    system_cmd_topic: str = "/systemcmd"
    qos_depth: int = 10


@dataclass
class ControlSettings:
    task_service: str = "/M2/Telebot_OS/add_task"
    walk_velocity_topic: str = "/M2/walk/vel_ref"
    walk_command_rate_hz: float = 10.0
    walk_command_timeout_sec: float = 0.5
    task_request_source: int = 0
    task_request_mode: int = 9
    allowed_policies: list[str] = field(
        default_factory=lambda: ["default", "default_lock", "stand", "walk"]
    )
    walk_policies: list[str] = field(default_factory=lambda: ["walk"])
    policy_aliases: dict[str, str] = field(default_factory=lambda: {"walk_new": "walk"})


@dataclass
class ServerSettings:
    host: str = "0.0.0.0"
    port: int = 8000


@dataclass
class ObserveSettings:
    enabled: bool = True
    node_name: str = "telelink_observe"
    discovery_poll_interval_sec: float = 2.0
    recordings_dir: str = "~/.local/share/telelink/recordings"
    default_live_window_sec: int = 30
    max_fields_per_client: int = 64
    max_points_per_field: int = 1200
    max_points_per_series_response: int = 1500
    max_emit_rate_hz: float = 10.0
    max_topics_per_recording: int = 32
    max_array_indexed_length: int = 32
    sqlite_flush_interval_ms: int = 250


@dataclass
class CameraSettings:
    # color_topic: str = "/camera_front/image/raw"
    color_topic: str = "/M2/head_camera/image_raw"
    fisheye0_topic: str = "/t265_front/image0/raw"
    fisheye1_topic: str = "/t265_front/image1/raw1"
    jpeg_quality: int = 75
    max_fps: float = 10.0
    node_name: str = "telelink_camera"


@dataclass
class MapSettings:
    map_topic: str = "/map"
    map_updates_topic: str = "/map_updates"
    initial_pose_topic: str = "/initialpose"
    navigate_to_pose_action: str = "/navigate_to_pose"
    plan_topic: str = "/plan"
    enabled: bool = True
    max_fps: float = 5.0
    node_name: str = "telelink_map"
    tf_node_name: str = "telelink_tf"
    map_frame: str = "map"
    robot_frame: str = "base_link"


@dataclass
class NativeSettings:
    """Settings for the C++ native backend.

    These control whether the high-performance C++ process is used
    and how it communicates with the Python side.
    """

    enabled: bool = False
    """Whether to enable the C++ native backend."""

    binary_path: str = ""
    """Path to the telelink_native binary. Empty = auto-detect."""

    shm_name: str = "telelink_sync"
    """POSIX shared memory segment name (used by both Python and C++)."""

    shm_size: int = 4096
    """Shared memory segment size in bytes (must be >= 128)."""

    heartbeat_interval_ms: int = 50
    """C++ heartbeat write interval in milliseconds."""

    heartbeat_timeout_ms: int = 500
    """Python-side heartbeat timeout before considering C++ stalled."""

    auto_restart: bool = True
    """Whether to auto-restart the C++ process if it crashes."""

    max_restart_count: int = 3
    """Max restart attempts before giving up."""

    control_enabled: bool = False
    """Phase 1+: Whether C++ handles control domain (ROS state + commands)."""

    observe_enabled: bool = False
    """Phase 4+: Whether C++ handles observe domain (topic discovery + data)."""


@dataclass
class RobotLauncherSettings:
    enabled: bool = False
    ros_ws_path: str = "~/ros_ws"
    setup_bash_paths: list[str] = field(default_factory=lambda: ["/opt/ros/humble/setup.bash", "~/ros_ws/install/setup.bash"])
    telebot_os_cmd: str = "ros2 run telebot_os telebotOS"
    stand_cmd: str = "ros2 run telebot_os service_call stand 1"
    sim_launch_cmd: str = "ros2 launch robot_bringup sim.launch.py"
    startup_timeout_sec: float = 15.0
    telebot_os_ready_delay_sec: float = 3.0
    service_wait_timeout_sec: float = 10.0


@dataclass
class AppConfig:
    profile: str = "default"
    available_profiles: list[str] = field(default_factory=lambda: ["default"])
    server: ServerSettings = field(default_factory=ServerSettings)
    ros: RosSettings = field(default_factory=RosSettings)
    control: ControlSettings = field(default_factory=ControlSettings)
    observe: ObserveSettings = field(default_factory=ObserveSettings)
    camera: CameraSettings = field(default_factory=CameraSettings)
    map: MapSettings = field(default_factory=MapSettings)
    native: NativeSettings = field(default_factory=NativeSettings)
    robot_launcher: RobotLauncherSettings = field(default_factory=RobotLauncherSettings)
    motors: list[MotorMapping] = field(default_factory=list)
    imus: list[ImuMapping] = field(default_factory=list)
    positions: list[ScalarChannelMapping] = field(default_factory=list)
    direct: list[ScalarChannelMapping] = field(default_factory=list)
