from __future__ import annotations

import logging
import math
import threading
from typing import Any

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig

LOGGER = logging.getLogger(__name__)


class NavigationCommandService:
    """Publishes navigation commands such as initial pose and Nav2 goals."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._rclpy: Any = None
        self._node: Any = None
        self._executor: Any = None
        self._thread: threading.Thread | None = None
        self._publisher: Any = None
        self._action_client: Any = None
        self._started = False
        self._start_lock = threading.Lock()

    def start(self) -> None:
        with self._start_lock:
            if self._started:
                return
            try:
                from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
                from geometry_msgs.msg import PoseWithCovarianceStamped
                from rclpy.action import ActionClient
                from nav2_msgs.action import NavigateToPose

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node("telelink_nav_cmd")

                qos_depth = self._config.ros.qos_depth
                self._publisher = self._node.create_publisher(
                    PoseWithCovarianceStamped,
                    self._config.map.initial_pose_topic,
                    qos_depth,
                )

                self._action_client = ActionClient(
                    self._node,
                    NavigateToPose,
                    self._config.map.navigate_to_pose_action,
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
                    "NavigationCommandService started (initial_pose_topic=%s, navigate_to_pose_action=%s)",
                    self._config.map.initial_pose_topic,
                    self._config.map.navigate_to_pose_action,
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

    def send_navigate_to_pose(self, x: float, y: float, yaw: float) -> None:
        """Send a NavigateToPose action goal to Nav2."""
        if self._action_client is None or self._node is None:
            LOGGER.warning("Cannot send navigate_to_pose: action client not ready")
            return
        try:
            from geometry_msgs.msg import PoseStamped
            from std_msgs.msg import Header

            if not self._action_client.server_is_ready():
                LOGGER.warning("NavigateToPose action server is not ready")
                return

            goal_msg = PoseStamped()
            goal_msg.header = Header()
            goal_msg.header.stamp = self._node.get_clock().now().to_msg()
            goal_msg.header.frame_id = self._config.map.map_frame

            goal_msg.pose.position.x = float(x)
            goal_msg.pose.position.y = float(y)
            goal_msg.pose.position.z = 0.0

            # yaw -> quaternion (Z-axis rotation)
            cy = math.cos(yaw * 0.5)
            sy = math.sin(yaw * 0.5)
            goal_msg.pose.orientation.x = 0.0
            goal_msg.pose.orientation.y = 0.0
            goal_msg.pose.orientation.z = float(sy)
            goal_msg.pose.orientation.w = float(cy)

            from nav2_msgs.action import NavigateToPose
            goal = NavigateToPose.Goal()
            goal.pose = goal_msg

            LOGGER.info("Sending NavigateToPose goal: x=%.3f y=%.3f yaw=%.3f", x, y, yaw)
            send_goal_future = self._action_client.send_goal_async(goal)

            def _on_goal_response(future):
                goal_handle = future.result()
                if not goal_handle.accepted:
                    LOGGER.warning("NavigateToPose goal was rejected")
                    return
                LOGGER.info("NavigateToPose goal accepted")

            send_goal_future.add_done_callback(_on_goal_response)
        except Exception:
            LOGGER.exception("Failed to send navigate_to_pose")

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("NavigationCommand executor spin error")

    def _cleanup(self) -> None:
        if self._action_client is not None:
            try:
                self._action_client.destroy()
            except Exception:
                pass
            self._action_client = None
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
