from __future__ import annotations

from textwrap import dedent

import pytest

from telelink_bridge.shared.config import PROFILE_ENV_VAR, load_config
from telelink_bridge.shared import ConfigError


def test_load_config_applies_profile_overrides_and_inheritance(tmp_path) -> None:
    config_path = tmp_path / "robot_mapping.yaml"
    config_path.write_text(
        dedent(
            """
            profile: compact
            server:
              host: 0.0.0.0
              port: 8000
            ros:
              system_state_topic: /base/state
              system_cmd_topic: /base/cmd
            control:
              allowed_policies: [default, walk]
              walk_policies: [walk]
              policy_aliases:
                walk_new: walk
            observe:
              recordings_dir: /tmp/base-recordings
            motors:
              - name: base_joint
                index: 0
                defaults: {position: 0.0, velocity: 0.0, effort: 0.0, kp: 5.0, kd: 0.5}
            imus:
              - name: base_imu
                index: 0
            positions: []
            direct: []
            profiles:
              shared:
                observe:
                  enabled: false
              compact:
                extends: shared
                ros:
                  system_cmd_topic: /compact/cmd
                observe:
                  recordings_dir: /tmp/compact-recordings
                motors:
                  - name: compact_joint
                    index: 0
                    defaults: {position: 1.0, velocity: 0.0, effort: 0.0, kp: 6.0, kd: 0.6}
                positions:
                  - name: slider_0
                    index: 0
                    default: 0.1
                    value_range: {min: -1.0, max: 1.0}
            """
        ),
        encoding="utf-8",
    )

    config = load_config(config_path)

    assert config.profile == "compact"
    assert config.available_profiles == ["default", "compact", "shared"]
    assert config.ros.system_state_topic == "/base/state"
    assert config.ros.system_cmd_topic == "/compact/cmd"
    assert config.observe.enabled is False
    assert config.observe.recordings_dir == "/tmp/compact-recordings"
    assert [item.name for item in config.motors] == ["compact_joint"]
    assert [item.name for item in config.imus] == ["base_imu"]
    assert [item.name for item in config.positions] == ["slider_0"]


def test_load_config_prefers_explicit_profile_over_environment(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "robot_mapping.yaml"
    config_path.write_text(
        dedent(
            """
            server: {host: 0.0.0.0, port: 8000}
            ros: {system_state_topic: /base/state, system_cmd_topic: /base/cmd}
            control:
              allowed_policies: [default, walk]
              walk_policies: [walk]
              policy_aliases: {walk_new: walk}
            observe: {recordings_dir: /tmp/base-recordings}
            motors: []
            imus: []
            positions: []
            direct: []
            profiles:
              alpha:
                ros: {system_cmd_topic: /alpha/cmd}
              beta:
                ros: {system_cmd_topic: /beta/cmd}
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv(PROFILE_ENV_VAR, "alpha")

    config = load_config(config_path, profile="beta")

    assert config.profile == "beta"
    assert config.ros.system_cmd_topic == "/beta/cmd"


def test_load_config_rejects_unknown_profile(tmp_path) -> None:
    config_path = tmp_path / "robot_mapping.yaml"
    config_path.write_text(
        dedent(
            """
            server: {host: 0.0.0.0, port: 8000}
            ros: {system_state_topic: /base/state, system_cmd_topic: /base/cmd}
            control:
              allowed_policies: [default, walk]
              walk_policies: [walk]
              policy_aliases: {walk_new: walk}
            observe: {recordings_dir: /tmp/base-recordings}
            motors: []
            imus: []
            positions: []
            direct: []
            profiles:
              alpha:
                ros: {system_cmd_topic: /alpha/cmd}
            """
        ),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Unknown config profile 'missing'"):
        load_config(config_path, profile="missing")
