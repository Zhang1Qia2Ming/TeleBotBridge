from __future__ import annotations

import logging
import math
import threading
from typing import Any

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig

LOGGER = logging.getLogger(__name__)


class TFService:
    """Subscribes to /tf and /tf_static and provides robot pose lookup."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._buffer: Any = None
        self._listener: Any = None
        self._rclpy: Any = None
        self._node: Any = None
        self._executor: Any = None
        self._thread: threading.Thread | None = None
        self._started = False
        self._start_lock = threading.Lock()

    def start(self) -> None:
        with self._start_lock:
            if self._started:
                return
            try:
                from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
                from tf2_ros import Buffer, TransformListener

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node(self._config.map.tf_node_name)

                self._buffer = Buffer(node=self._node)
                self._listener = TransformListener(self._buffer, self._node)

                self._executor = MultiThreadedExecutor(num_threads=2)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                    name="tf-spin",
                )
                self._thread.start()
                self._started = True
                LOGGER.info(
                    "TFService started (map_frame=%s robot_frame=%s)",
                    self._config.map.map_frame,
                    self._config.map.robot_frame,
                )
            except Exception:
                LOGGER.exception("TFService failed to start")
                self._cleanup()

    def stop(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._started = False
            self._cleanup()
            LOGGER.info("TFService stopped")

    def get_robot_pose(self) -> dict[str, float] | None:
        if self._buffer is None:
            return None
        try:
            from rclpy.time import Time

            transform = self._buffer.lookup_transform(
                self._config.map.map_frame,
                self._config.map.robot_frame,
                Time(),
            )
            t = transform.transform.translation
            q = transform.transform.rotation
            # Quaternion -> yaw (Z-axis rotation)
            yaw = math.atan2(
                2.0 * (q.w * q.z + q.x * q.y),
                1.0 - 2.0 * (q.y * q.y + q.z * q.z),
            )
            return {
                "x": float(t.x),
                "y": float(t.y),
                "yaw": float(yaw),
            }
        except Exception:
            return None

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("TF executor spin error")

    def _cleanup(self) -> None:
        if self._executor is not None:
            try:
                self._executor.shutdown()
            except Exception:
                pass
            self._executor = None
        if self._node is not None:
            try:
                self._node.destroy_node()
            except Exception:
                pass
            self._node = None
        if self._rclpy is not None:
            release_rclpy()
            self._rclpy = None
