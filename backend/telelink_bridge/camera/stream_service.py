from __future__ import annotations

import logging
import threading
from typing import Any

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig
from .frame_encoder import encode_image_msg

LOGGER = logging.getLogger(__name__)

_STREAM_TOPICS = {
    "color": "color_topic",
    "fisheye0": "fisheye0_topic",
    "fisheye1": "fisheye1_topic",
}


class CameraStreamService:
    """Subscribes to three ROS2 image topics and maintains latest JPEG frame per stream."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._frames: dict[str, bytes] = {}
        self._lock = threading.Lock()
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
                from sensor_msgs.msg import Image

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node(self._config.camera.node_name)

                qos_depth = self._config.ros.qos_depth
                cam = self._config.camera

                self._node.create_subscription(
                    Image, cam.color_topic, self._make_callback("color"), qos_depth
                )
                self._node.create_subscription(
                    Image, cam.fisheye0_topic, self._make_callback("fisheye0"), qos_depth
                )
                self._node.create_subscription(
                    Image, cam.fisheye1_topic, self._make_callback("fisheye1"), qos_depth
                )

                self._executor = MultiThreadedExecutor(num_threads=2)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                    name="camera-spin",
                )
                self._thread.start()
                self._started = True
                LOGGER.info("CameraStreamService started")
            except Exception:
                LOGGER.exception("CameraStreamService failed to start")
                self._cleanup()

    def stop(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._started = False
            self._cleanup()
            LOGGER.info("CameraStreamService stopped")

    def get_latest_frame(self, stream_name: str) -> bytes | None:
        with self._lock:
            return self._frames.get(stream_name)

    # ------------------------------------------------------------------

    def _make_callback(self, stream_name: str):
        quality = self._config.camera.jpeg_quality

        def callback(msg: Any) -> None:
            frame = encode_image_msg(msg, quality)
            if frame is not None:
                with self._lock:
                    self._frames[stream_name] = frame

        return callback

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("Camera executor spin error")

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
