from __future__ import annotations

import logging
import threading
from typing import Any

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig

LOGGER = logging.getLogger(__name__)


class NavigationPathService:
    """Subscribes to /plan and caches the latest global path for visualization."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._path_points: list[dict[str, float]] = []
        self._path_version: int = 0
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
                from nav_msgs.msg import Path

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node("telelink_nav_path")

                qos_depth = self._config.ros.qos_depth
                self._node.create_subscription(
                    Path,
                    self._config.map.plan_topic,
                    self._on_path,
                    qos_depth,
                )

                self._executor = MultiThreadedExecutor(num_threads=1)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                    name="nav-path-spin",
                )
                self._thread.start()
                self._started = True
                LOGGER.info(
                    "NavigationPathService started (topic=%s, qos_depth=%d)",
                    self._config.map.plan_topic,
                    qos_depth,
                )
            except Exception:
                LOGGER.exception("NavigationPathService failed to start")
                self._cleanup()

    def stop(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._started = False
            self._cleanup()
            LOGGER.info("NavigationPathService stopped")

    def get_path(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._path_points:
                return None
            return {
                "points": self._path_points,
                "version": self._path_version,
            }

    def _on_path(self, msg: Any) -> None:
        try:
            points = []
            for pose_stamped in msg.poses:
                p = pose_stamped.pose.position
                points.append({"x": float(p.x), "y": float(p.y)})

            with self._lock:
                self._path_points = points
                self._path_version += 1
            LOGGER.info(
                "Received path on %s: %d points, version=%d",
                self._config.map.plan_topic,
                len(points),
                self._path_version,
            )
        except Exception:
            LOGGER.exception("Failed to process %s", self._config.map.plan_topic)

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("NavigationPath executor spin error")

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
