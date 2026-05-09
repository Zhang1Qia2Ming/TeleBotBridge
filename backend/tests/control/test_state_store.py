from __future__ import annotations

from telelink_bridge.control import CommandAdapter
from telelink_bridge.control import StateStore


def test_store_filters_sections_and_names(app_config, fake_state_message) -> None:
    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    store.update_state(
        {
            "stamp": {"sec": 1, "nanosec": 2},
            "motors": [
                {"name": "joint_0", "index": 0, "position": 0.1, "velocity": 0.2, "effort": 0.3, "temperature": 30},
                {"name": "joint_1", "index": 1, "position": 1.1, "velocity": 1.2, "effort": 1.3, "temperature": 31},
            ],
            "imus": [{"name": "base_imu", "index": 0}],
            "positions": [{"name": "slider_0", "index": 0, "value": 0.8}],
        }
    )

    subscription = command_adapter.parse_subscription(
        {"rate_hz": 5, "sections": ["motors", "positions"], "names": {"motors": ["joint_1"]}}
    )
    payload = store.get_state_payload(subscription, message_type="state_update")

    assert payload["type"] == "state_update"
    assert payload["available"] is True
    assert payload["motors"] == [
        {"name": "joint_1", "index": 1, "position": 1.1, "velocity": 1.2, "effort": 1.3, "temperature": 31}
    ]
    assert payload["imus"] == []
    assert payload["positions"] == [{"name": "slider_0", "index": 0, "value": 0.8}]


def test_store_returns_empty_payload_before_first_state(app_config) -> None:
    command_adapter = CommandAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    subscription = command_adapter.parse_subscription({"rate_hz": 0, "sections": ["motors", "imus", "positions"]})

    payload = store.get_state_payload(subscription, message_type="state_snapshot")

    assert payload == {
        "type": "state_snapshot",
        "available": False,
        "stamp": None,
        "motors": [],
        "imus": [],
        "positions": [],
    }
