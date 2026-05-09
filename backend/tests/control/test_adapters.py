from __future__ import annotations

import pytest

from telelink_bridge.control import CommandAdapter, StateAdapter
from telelink_bridge.shared import ValidationError


def test_state_adapter_maps_named_snapshot(app_config, fake_state_message) -> None:
    adapter = StateAdapter(app_config)

    payload = adapter.from_system_state(fake_state_message)

    assert payload["stamp"] == {"sec": 1, "nanosec": 2}
    assert payload["motors"][0]["name"] == "joint_0"
    assert payload["motors"][1]["temperature"] == 31
    assert payload["imus"][0]["name"] == "base_imu"
    assert payload["positions"][0] == {"name": "slider_0", "index": 0, "value": 0.8}


def test_semantic_publish_updates_only_named_targets(app_config) -> None:
    adapter = CommandAdapter(app_config)
    shadow = adapter.build_initial_shadow()

    next_shadow = adapter.apply_publish_request(
        {
            "type": "publish_cmd",
            "request_id": "cmd-001",
            "mode": "semantic",
            "commands": {
                "motors": [{"name": "joint_0", "position": 1.0, "kp": 10.0, "kd": 1.0}],
                "positions": [{"name": "slider_0", "value": 0.2}],
                "direct": [{"name": "pump_enable", "value": 1}],
            },
        },
        shadow,
    )

    assert next_shadow.motor_cmds[0].position == 1.0
    assert next_shadow.motor_cmds[0].kp == 10.0
    assert next_shadow.motor_cmds[1].kp == 6.0
    assert next_shadow.pos_cmds == [0.2]
    assert next_shadow.direct_cmds == [1]


def test_parse_publish_command_returns_domain_object(app_config) -> None:
    adapter = CommandAdapter(app_config)

    command = adapter.parse_publish_command(
        {
            "type": "publish_cmd",
            "request_id": "cmd-001",
            "mode": "semantic",
            "commands": {"motors": [{"name": "joint_0", "position": 1.0}]},
        }
    )

    assert command.request_id == "cmd-001"
    assert command.mode == "semantic"
    assert command.commands == {"motors": [{"name": "joint_0", "position": 1.0}]}
    assert command.payload is None


def test_raw_publish_requires_lengths_to_match_mapping(app_config) -> None:
    adapter = CommandAdapter(app_config)
    shadow = adapter.build_initial_shadow()

    with pytest.raises(ValidationError, match="motor_cmds length"):
        adapter.apply_publish_request(
            {
                "type": "publish_cmd",
                "request_id": "cmd-002",
                "mode": "raw",
                "payload": {
                    "motor_cmds": [{"position": 0, "velocity": 0, "effort": 0, "kp": 0, "kd": 0}],
                    "pos_cmds": [0.0],
                    "direct_cmds": [0],
                },
            },
            shadow,
        )


def test_direct_semantic_value_must_fit_uint16_and_range(app_config) -> None:
    adapter = CommandAdapter(app_config)
    shadow = adapter.build_initial_shadow()

    with pytest.raises(ValidationError, match="between 0 and 65535"):
        adapter.apply_publish_request(
            {
                "type": "publish_cmd",
                "request_id": "cmd-003",
                "mode": "semantic",
                "commands": {"direct": [{"name": "pump_enable", "value": -1}]},
            },
            shadow,
        )


def test_build_raw_publish_template_uses_config_defaults(app_config) -> None:
    adapter = CommandAdapter(app_config)

    template = adapter.build_raw_publish_template()

    assert template["type"] == "publish_cmd"
    assert template["request_id"] == ""
    assert template["mode"] == "raw"
    assert template["payload"]["motor_cmds"] == [
        {"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5},
        {"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 6.0, "kd": 0.6},
    ]
    assert template["payload"]["pos_cmds"] == [0.0]
    assert template["payload"]["direct_cmds"] == [0]


def test_systemcmd_preview_matches_shadow_shape(app_config) -> None:
    adapter = CommandAdapter(app_config)
    shadow = adapter.build_initial_shadow()
    shadow.motor_cmds[0].position = 1.25
    shadow.pos_cmds[0] = 0.2
    shadow.direct_cmds[0] = 1

    preview = adapter.to_systemcmd_preview(shadow)

    assert preview == {
        "stamp": "auto-filled by backend",
        "motor_cmds": [
            {"position": 1.25, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5},
            {"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 6.0, "kd": 0.6},
        ],
        "pos_cmds": [0.2],
        "direct_cmds": [1],
    }


def test_subscription_parser_rejects_unknown_sections(app_config) -> None:
    adapter = CommandAdapter(app_config)

    with pytest.raises(ValidationError, match="subset"):
        adapter.parse_subscription({"rate_hz": 10, "sections": ["motors", "unknown"]})


def test_policy_switch_normalizes_alias(app_config) -> None:
    adapter = CommandAdapter(app_config)

    command = adapter.parse_policy_switch(
        {
            "type": "switch_policy",
            "request_id": "policy-001",
            "policy_name": "walk_new",
        }
    )

    assert command.request_id == "policy-001"
    assert command.policy_name == "walk"


def test_policy_switch_rejects_unknown_policy(app_config) -> None:
    adapter = CommandAdapter(app_config)

    with pytest.raises(ValidationError, match="policy_name must be one of"):
        adapter.parse_policy_switch(
            {
                "type": "switch_policy",
                "request_id": "policy-002",
                "policy_name": "fly",
            }
        )


def test_walk_velocity_parser_accepts_nested_velocity_object(app_config) -> None:
    adapter = CommandAdapter(app_config)

    command = adapter.parse_walk_velocity(
        {
            "type": "set_walk_velocity",
            "request_id": "walk-001",
            "velocity": {"vx": 0.2, "vy": 0.0, "vz": -0.1},
        }
    )

    assert command.request_id == "walk-001"
    assert command.mode == "once"
    assert command.vx == 0.2
    assert command.vy == 0.0
    assert command.vz == -0.1


def test_walk_velocity_parser_accepts_hold_mode(app_config) -> None:
    adapter = CommandAdapter(app_config)

    command = adapter.parse_walk_velocity(
        {
            "type": "set_walk_velocity",
            "request_id": "walk-002",
            "mode": "hold",
            "vx": 0.1,
            "vy": -0.2,
            "vz": 0.3,
        }
    )

    assert command.request_id == "walk-002"
    assert command.mode == "hold"
    assert command.vx == 0.1
    assert command.vy == -0.2
    assert command.vz == 0.3


def test_walk_velocity_parser_requires_all_components(app_config) -> None:
    adapter = CommandAdapter(app_config)

    with pytest.raises(ValidationError, match="velocity requires fields: vz"):
        adapter.parse_walk_velocity(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-002",
                "vx": 0.2,
                "vy": 0.0,
            }
        )


def test_walk_velocity_parser_rejects_invalid_mode(app_config) -> None:
    adapter = CommandAdapter(app_config)

    with pytest.raises(ValidationError, match="mode must be once or hold"):
        adapter.parse_walk_velocity(
            {
                "type": "set_walk_velocity",
                "request_id": "walk-003",
                "mode": "stream",
                "vx": 0.2,
                "vy": 0.0,
                "vz": 0.1,
            }
        )
