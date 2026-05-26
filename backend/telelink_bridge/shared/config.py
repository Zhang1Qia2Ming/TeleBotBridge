from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

from .exceptions import ConfigError
from .types import (
    AppConfig,
    ControlSettings,
    ImuMapping,
    MapSettings,
    MotorMapping,
    NativeSettings,
    ObserveSettings,
    RobotLauncherSettings,
    RosSettings,
    ScalarChannelMapping,
    ServerSettings,
    ValueRange,
)


DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "robot_mapping.yaml"
WORKDIR_CONFIG_PATH = Path.cwd() / "config" / "robot_mapping.yaml"
PROFILE_ENV_VAR = "TELELINK_PROFILE"
PROFILE_DEFAULT = "default"


def load_config(path: str | Path | None = None, profile: str | None = None) -> AppConfig:
    config_path = Path(path) if path is not None else _resolve_default_config_path()
    if not config_path.exists():
        raise ConfigError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    raw = _require_object(raw, section="config")
    selected_profile = _resolve_selected_profile(raw, requested_profile=profile)
    merged = _apply_profile(raw, selected_profile)
    available_profiles = _collect_available_profiles(raw, selected_profile)

    config = AppConfig(
        profile=selected_profile or PROFILE_DEFAULT,
        available_profiles=available_profiles,
        server=_parse_server(merged.get("server", {})),
        ros=_parse_ros(merged.get("ros", {})),
        control=_parse_control(merged.get("control", {})),
        observe=_parse_observe(merged.get("observe", {})),
        motors=_parse_motors(merged.get("motors", [])),
        imus=_parse_imus(merged.get("imus", [])),
        positions=_parse_scalars(merged.get("positions", []), section="positions"),
        direct=_parse_scalars(merged.get("direct", []), section="direct"),
        native=_parse_native(merged.get("native", {})),
        map=_parse_map(merged.get("map", {})),
        robot_launcher=_parse_robot_launcher(merged.get("robot_launcher", {})),
    )
    _validate_unique_names(config)
    _validate_unique_indexes(config)
    return config


def _resolve_default_config_path() -> Path:
    if WORKDIR_CONFIG_PATH.exists():
        return WORKDIR_CONFIG_PATH
    return DEFAULT_CONFIG_PATH


def _resolve_selected_profile(raw: dict[str, Any], *, requested_profile: str | None) -> str | None:
    explicit = str(requested_profile).strip() if requested_profile is not None else ""
    if explicit:
        return explicit
    env_profile = os.getenv(PROFILE_ENV_VAR, "").strip()
    if env_profile:
        return env_profile
    for key in ("active_profile", "profile"):
        value = raw.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _apply_profile(raw: dict[str, Any], selected_profile: str | None) -> dict[str, Any]:
    base = {
        key: copy.deepcopy(value)
        for key, value in raw.items()
        if key not in {"profiles", "profile", "active_profile"}
    }
    if not selected_profile or selected_profile == PROFILE_DEFAULT:
        return base
    overrides = _resolve_profile_overrides(raw, selected_profile, stack=[])
    return _merge_config_dicts(base, overrides)


def _collect_available_profiles(raw: dict[str, Any], selected_profile: str | None) -> list[str]:
    profiles = raw.get("profiles", {})
    if profiles is None:
        names: list[str] = []
    else:
        profiles = _require_object(profiles, section="profiles")
        names = sorted(str(name) for name in profiles.keys())
    if PROFILE_DEFAULT not in names:
        names.insert(0, PROFILE_DEFAULT)
    if selected_profile and selected_profile not in names:
        names.append(selected_profile)
    return names


def _resolve_profile_overrides(raw: dict[str, Any], profile_name: str, *, stack: list[str]) -> dict[str, Any]:
    profiles = raw.get("profiles", {})
    profiles = _require_object(profiles, section="profiles")
    if profile_name not in profiles:
        available = ", ".join(sorted(str(name) for name in profiles.keys())) or PROFILE_DEFAULT
        raise ConfigError(f"Unknown config profile '{profile_name}'. Available profiles: {available}")
    if profile_name in stack:
        cycle = " -> ".join([*stack, profile_name])
        raise ConfigError(f"Detected config profile inheritance cycle: {cycle}")

    profile_raw = _require_object(profiles[profile_name], section=f"profiles.{profile_name}")
    parent_name = str(profile_raw.get("extends", "")).strip()
    merged: dict[str, Any] = {}
    if parent_name:
        merged = _resolve_profile_overrides(raw, parent_name, stack=[*stack, profile_name])
    body = {key: copy.deepcopy(value) for key, value in profile_raw.items() if key != "extends"}
    return _merge_config_dicts(merged, body)


def _merge_config_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = _merge_config_dicts(current, value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _require_object(raw: Any, *, section: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{section} must be an object")
    return raw


def _parse_server(raw: dict[str, Any]) -> ServerSettings:
    raw = _require_object(raw, section="server")
    return ServerSettings(host=str(raw.get("host", "0.0.0.0")), port=int(raw.get("port", 8000)))


def _parse_ros(raw: dict[str, Any]) -> RosSettings:
    raw = _require_object(raw, section="ros")
    return RosSettings(
        node_name=str(raw.get("node_name", "telelink_bridge")),
        system_state_topic=str(raw.get("system_state_topic", "/systemstate")),
        system_cmd_topic=str(raw.get("system_cmd_topic", "/systemcmd")),
        qos_depth=int(raw.get("qos_depth", 10)),
    )


def _parse_control(raw: dict[str, Any]) -> ControlSettings:
    raw = _require_object(raw, section="control")
    return ControlSettings(
        task_service=str(raw.get("task_service", "/M2/Telebot_OS/add_task")),
        walk_velocity_topic=str(raw.get("walk_velocity_topic", "/M2/walk/vel_ref")),
        walk_command_rate_hz=float(raw.get("walk_command_rate_hz", 10.0)),
        walk_command_timeout_sec=float(raw.get("walk_command_timeout_sec", 0.5)),
        task_request_source=int(raw.get("task_request_source", 0)),
        task_request_mode=int(raw.get("task_request_mode", 9)),
        allowed_policies=[
            str(item) for item in raw.get("allowed_policies", ["default", "default_lock", "stand", "walk"])
        ],
        walk_policies=[str(item) for item in raw.get("walk_policies", ["walk"])],
        policy_aliases={
            str(key): str(value)
            for key, value in (raw.get("policy_aliases", {"walk_new": "walk"}) or {}).items()
        },
    )


def _parse_observe(raw: dict[str, Any]) -> ObserveSettings:
    raw = _require_object(raw, section="observe")
    return ObserveSettings(
        enabled=bool(raw.get("enabled", True)),
        node_name=str(raw.get("node_name", "telelink_observe")),
        discovery_poll_interval_sec=float(raw.get("discovery_poll_interval_sec", 2.0)),
        recordings_dir=str(raw.get("recordings_dir", "~/.local/share/telelink/recordings")),
        default_live_window_sec=int(raw.get("default_live_window_sec", 30)),
        max_fields_per_client=int(raw.get("max_fields_per_client", 64)),
        max_points_per_field=int(raw.get("max_points_per_field", 1200)),
        max_points_per_series_response=int(raw.get("max_points_per_series_response", 1500)),
        max_emit_rate_hz=float(raw.get("max_emit_rate_hz", 10.0)),
        max_topics_per_recording=int(raw.get("max_topics_per_recording", 32)),
        max_array_indexed_length=int(raw.get("max_array_indexed_length", 32)),
        sqlite_flush_interval_ms=int(raw.get("sqlite_flush_interval_ms", 250)),
    )


def _parse_motors(items: list[dict[str, Any]]) -> list[MotorMapping]:
    if not isinstance(items, list):
        raise ConfigError("motors must be an array")
    motors: list[MotorMapping] = []
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError(f"Motor mapping must be an object: {item!r}")
        defaults = item.get("defaults", {}) or {}
        limits = item.get("limits", {}) or {}
        motors.append(
            MotorMapping(
                name=_require_name(item),
                index=int(item["index"]),
                defaults={str(key): float(value) for key, value in defaults.items()},
                limits={str(key): _parse_range(value) for key, value in limits.items()},
            )
        )
    return sorted(motors, key=lambda entry: entry.index)


def _parse_imus(items: list[dict[str, Any]]) -> list[ImuMapping]:
    if not isinstance(items, list):
        raise ConfigError("imus must be an array")
    imus: list[ImuMapping] = []
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError(f"IMU mapping must be an object: {item!r}")
        imus.append(ImuMapping(name=_require_name(item), index=int(item["index"])))
    return sorted(imus, key=lambda entry: entry.index)


def _parse_scalars(items: list[dict[str, Any]], *, section: str) -> list[ScalarChannelMapping]:
    if not isinstance(items, list):
        raise ConfigError(f"{section} must be an array")
    channels: list[ScalarChannelMapping] = []
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError(f"{section} mapping must be an object: {item!r}")
        default = item.get("default", 0)
        value_range = _parse_range(item.get("value_range"))
        channels.append(
            ScalarChannelMapping(
                name=_require_name(item),
                index=int(item["index"]),
                default=int(default) if section == "direct" else float(default),
                value_range=value_range,
            )
        )
    return sorted(channels, key=lambda entry: entry.index)


def _require_name(item: dict[str, Any]) -> str:
    name = str(item.get("name", "")).strip()
    if not name:
        raise ConfigError(f"Each mapping entry requires a non-empty name: {item}")
    if "index" not in item:
        raise ConfigError(f"Each mapping entry requires an index: {item}")
    return name


def _parse_map(raw: dict[str, Any]) -> MapSettings:
    raw = _require_object(raw, section="map")
    return MapSettings(
        map_topic=str(raw.get("map_topic", "/map")),
        map_updates_topic=str(raw.get("map_updates_topic", "/map_updates")),
        initial_pose_topic=str(raw.get("initial_pose_topic", "/initialpose")),
        navigate_to_pose_action=str(raw.get("navigate_to_pose_action", "/navigate_to_pose")),
        plan_topic=str(raw.get("plan_topic", "/plan")),
        enabled=bool(raw.get("enabled", True)),
        max_fps=float(raw.get("max_fps", 5.0)),
        node_name=str(raw.get("node_name", "telelink_map")),
        tf_node_name=str(raw.get("tf_node_name", "telelink_tf")),
        map_frame=str(raw.get("map_frame", "map")),
        robot_frame=str(raw.get("robot_frame", "base_link")),
    )


def _parse_native(raw: dict[str, Any]) -> NativeSettings:
    raw = _require_object(raw, section="native")
    return NativeSettings(
        enabled=bool(raw.get("enabled", False)),
        binary_path=str(raw.get("binary_path", "")),
        shm_name=str(raw.get("shm_name", "telelink_sync")),
        shm_size=int(raw.get("shm_size", 4096)),
        heartbeat_interval_ms=int(raw.get("heartbeat_interval_ms", 50)),
        heartbeat_timeout_ms=int(raw.get("heartbeat_timeout_ms", 500)),
        auto_restart=bool(raw.get("auto_restart", True)),
        max_restart_count=int(raw.get("max_restart_count", 3)),
        control_enabled=bool(raw.get("control_enabled", False)),
        observe_enabled=bool(raw.get("observe_enabled", False)),
    )


def _parse_robot_launcher(raw: dict[str, Any]) -> RobotLauncherSettings:
    raw = _require_object(raw, section="robot_launcher")
    setup_paths = raw.get("setup_bash_paths")
    if setup_paths is None:
        setup_paths = ["/opt/ros/humble/setup.bash", "~/ros_ws/install/setup.bash"]
    return RobotLauncherSettings(
        enabled=bool(raw.get("enabled", False)),
        ros_ws_path=str(raw.get("ros_ws_path", "~/ros_ws")),
        setup_bash_paths=[str(item) for item in setup_paths],
        telebot_os_cmd=str(raw.get("telebot_os_cmd", "ros2 run telebot_os telebotOS")),
        stand_cmd=str(raw.get("stand_cmd", "ros2 run telebot_os service_call stand 1")),
        sim_launch_cmd=str(raw.get("sim_launch_cmd", "ros2 launch robot_bringup sim.launch.py")),
        startup_timeout_sec=float(raw.get("startup_timeout_sec", 15.0)),
        telebot_os_ready_delay_sec=float(raw.get("telebot_os_ready_delay_sec", 3.0)),
        service_wait_timeout_sec=float(raw.get("service_wait_timeout_sec", 10.0)),
    )


def _parse_range(raw: dict[str, Any] | None) -> ValueRange:
    raw = raw or {}
    return ValueRange(min=raw.get("min"), max=raw.get("max"))


def _validate_unique_names(config: AppConfig) -> None:
    sections = {
        "motors": [item.name for item in config.motors],
        "imus": [item.name for item in config.imus],
        "positions": [item.name for item in config.positions],
        "direct": [item.name for item in config.direct],
    }
    for section, names in sections.items():
        if len(names) != len(set(names)):
            raise ConfigError(f"Duplicate names found in {section}")


def _validate_unique_indexes(config: AppConfig) -> None:
    sections = {
        "motors": [item.index for item in config.motors],
        "imus": [item.index for item in config.imus],
        "positions": [item.index for item in config.positions],
        "direct": [item.index for item in config.direct],
    }
    for section, indexes in sections.items():
        if len(indexes) != len(set(indexes)):
            raise ConfigError(f"Duplicate indexes found in {section}")
