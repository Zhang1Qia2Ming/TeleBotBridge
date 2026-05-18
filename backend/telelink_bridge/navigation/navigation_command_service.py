from __future__ import annotations

import logging
import math
import threading
from typing import Any

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig

LOGGER = logging.getLogger(__name__)


class NavigationCommandService:
    """Publishes navigation commands such as initial pose."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._rclpy: Any = None
        self._node: Any = None
        self._executor: Any = None
        self._thread: threading.Thread | None = None
        self._publisher: Any = None
        self._started = False
        self._start_lock = threading.Lock()

    def start(self) -> None:
        with self._start_lock:
            if self._started:
                return
            try:
                from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
                from geometry_msgs.msg import PoseWithCovarianceStamped

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node("telelink_nav_cmd")

                qos_depth = self._config.ros.qos_depth
                self._publisher = self._node.create_publisher(
                    PoseWithCovarianceStamped,
                    self._config.map.initial_pose_topic,
                    qos_depth,
                )

                self._executor = MultiThreadedExecutor(num_threads=2)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                    name="nav-cmd-spin",
                )
                self._thread.start()
                self._started = True
                LOGGER.info(
                    "NavigationCommandService started (initial_pose_topic=%s)",
                    self._config.map.initial_pose_topic,
                )
            except Exception:
                LOGGER.exception("NavigationCommandService failed to start")
                self._cleanup()

    def stop(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._started = False
            self._cleanup()
            LOGGER.info("NavigationCommandService stopped")

    def publish_initial_pose(self, x: float, y: float, yaw: float) -> None:
        if self._publisher is None or self._node is None:
            LOGGER.warning("Cannot publish initial pose: publisher not ready")
            return
        try:
            from geometry_msgs.msg import PoseWithCovarianceStamped
            from std_msgs.msg import Header

            msg = PoseWithCovarianceStamped()
            msg.header = Header()
            msg.header.stamp = self._node.get_clock().now().to_msg()
            msg.header.frame_id = self._config.map.map_frame

            msg.pose.pose.position.x = float(x)
            msg.pose.pose.position.y = float(y)
            msg.pose.pose.position.z = 0.0

            # yaw -> quaternion (Z-axis rotation)
            cy = math.cos(yaw * 0.5)
            sy = math.sin(yaw * 0.5)
            msg.pose.pose.orientation.x = 0.0
            msg.pose.pose.orientation.y = 0.0
            msg.pose.pose.orientation.z = float(sy)
            msg.pose.pose.orientation.w = float(cy)

            # Default covariance: small variance for x, y, yaw; unknown for z, roll, pitch
            msg.pose.covariance = [
                0.25, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.25, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                0.0, 0.0, 0.0, 0.0, 0.0, 0.06853891945200942,
            ]

            self._publisher.publish(msg)
            LOGGER.info("Published initial pose: x=%.3f y=%.3f yaw=%.3f", x, y, yaw)
        except Exception:
            LOGGER.exception("Failed to publish initial pose")

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("NavigationCommand executor spin error")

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
        self._publisher = None
