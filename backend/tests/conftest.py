from __future__ import annotations

from types import SimpleNamespace

import pytest

from telelink_bridge.shared import (
    AppConfig,
    ImuMapping,
    MotorMapping,
    ObserveSettings,
    RosSettings,
    ScalarChannelMapping,
    ServerSettings,
    ValueRange,
)


@pytest.fixture()
def app_config(tmp_path) -> AppConfig:
    return AppConfig(
        server=ServerSettings(host="127.0.0.1", port=8000),
        ros=RosSettings(),
        observe=ObserveSettings(
            enabled=True,
            recordings_dir=str(tmp_path / "recordings"),
            default_live_window_sec=30,
            max_fields_per_client=64,
            max_points_per_field=1200,
            max_points_per_series_response=1500,
            max_topics_per_recording=32,
            max_array_indexed_length=32,
            sqlite_flush_interval_ms=1,
        ),
        motors=[
            MotorMapping(
                name="joint_0",
                index=0,
                defaults={"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 5.0, "kd": 0.5},
                limits={
                    "position": ValueRange(min=-3.14, max=3.14),
                    "velocity": ValueRange(min=-5.0, max=5.0),
                    "effort": ValueRange(min=-20.0, max=20.0),
                    "kp": ValueRange(min=0.0, max=20.0),
                    "kd": ValueRange(min=0.0, max=5.0),
                },
            ),
            MotorMapping(
                name="joint_1",
                index=1,
                defaults={"position": 0.0, "velocity": 0.0, "effort": 0.0, "kp": 6.0, "kd": 0.6},
                limits={},
            ),
        ],
        imus=[ImuMapping(name="base_imu", index=0)],
        positions=[
            ScalarChannelMapping(
                name="slider_0",
                index=0,
                default=0.0,
                value_range=ValueRange(min=-1.0, max=1.0),
            )
        ],
        direct=[
            ScalarChannelMapping(
                name="pump_enable",
                index=0,
                default=0,
                value_range=ValueRange(min=0, max=1),
            )
        ],
    )


@pytest.fixture()
def fake_state_message() -> SimpleNamespace:
    return SimpleNamespace(
        stamp=SimpleNamespace(sec=1, nanosec=2),
        motor_states=[
            SimpleNamespace(position=0.1, velocity=0.2, effort=0.3, temperature=30),
            SimpleNamespace(position=1.1, velocity=1.2, effort=1.3, temperature=31),
        ],
        imu_states=[
            SimpleNamespace(
                orientation=[0.0, 0.0, 0.0, 1.0],
                angular_velocity=[0.1, 0.2, 0.3],
                linear_acceleration=[1.0, 2.0, 3.0],
                rpy=[0.01, 0.02, 0.03],
            )
        ],
        pos_states=[0.8],
    )
