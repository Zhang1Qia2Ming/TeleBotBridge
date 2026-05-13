from __future__ import annotations

import base64
import io
import logging
import threading
from typing import Any

import numpy as np
from PIL import Image

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig

LOGGER = logging.getLogger(__name__)


class MapService:
    """Subscribes to /map and /map_updates, maintains a rendered PNG of the occupancy grid."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._grid: np.ndarray | None = None
        self._info: dict[str, Any] | None = None
        self._png_base64: str | None = None
        self._png_version: int = 0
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
                from nav_msgs.msg import OccupancyGrid

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._node = rclpy.create_node(self._config.map.node_name)

                qos_depth = self._config.ros.qos_depth

                self._node.create_subscription(
                    OccupancyGrid,
                    self._config.map.map_topic,
                    self._on_map,
                    qos_depth,
                )

                try:
                    from map_msgs.msg import OccupancyGridUpdate

                    self._node.create_subscription(
                        OccupancyGridUpdate,
                        self._config.map.map_updates_topic,
                        self._on_map_update,
                        qos_depth,
                    )
                    LOGGER.info("Subscribed to %s", self._config.map.map_updates_topic)
                except Exception:
                    LOGGER.warning(
                        "%s subscription failed (map_msgs may not be available)",
                        self._config.map.map_updates_topic,
                    )

                self._executor = MultiThreadedExecutor(num_threads=2)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                    name="map-spin",
                )
                self._thread.start()
                self._started = True
                LOGGER.info("MapService started (topic=%s)", self._config.map.map_topic)
            except Exception:
                LOGGER.exception("MapService failed to start")
                self._cleanup()

    def stop(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._started = False
            self._cleanup()
            LOGGER.info("MapService stopped")

    def get_map_image_base64(self) -> str | None:
        with self._lock:
            return self._png_base64

    def get_map_info(self) -> dict[str, Any] | None:
        with self._lock:
            return self._info.copy() if self._info else None

    def get_png_version(self) -> int:
        with self._lock:
            return self._png_version

    def _on_map(self, msg: Any) -> None:
        try:
            width = msg.info.width
            height = msg.info.height
            data = np.array(msg.data, dtype=np.int8).reshape((height, width))

            with self._lock:
                self._grid = data.copy()
                self._info = {
                    "resolution": float(msg.info.resolution),
                    "width": int(width),
                    "height": int(height),
                    "origin": {
                        "x": float(msg.info.origin.position.x),
                        "y": float(msg.info.origin.position.y),
                        "z": float(msg.info.origin.position.z),
                    },
                }
                self._png_base64 = self._encode_grid_to_base64(data)
                self._png_version += 1
                LOGGER.debug("Map updated: %dx%d", width, height)
        except Exception:
            LOGGER.exception("Failed to process /map")

    def _on_map_update(self, msg: Any) -> None:
        try:
            with self._lock:
                if self._grid is None:
                    return
                x = int(msg.x)
                y = int(msg.y)
                w = int(msg.width)
                h = int(msg.height)
                update_data = np.array(msg.data, dtype=np.int8).reshape((h, w))

                x_end = min(x + w, self._grid.shape[1])
                y_end = min(y + h, self._grid.shape[0])
                update_w = x_end - x
                update_h = y_end - y

                if update_w <= 0 or update_h <= 0:
                    return

                self._grid[y:y_end, x:x_end] = update_data[:update_h, :update_w]
                self._png_base64 = self._encode_grid_to_base64(self._grid)
                self._png_version += 1
                LOGGER.debug(
                    "Map updated via %s: x=%d y=%d %dx%d",
                    self._config.map.map_updates_topic,
                    x,
                    y,
                    update_w,
                    update_h,
                )
        except Exception:
            LOGGER.exception("Failed to process /map_updates")

    @staticmethod
    def _encode_grid_to_base64(grid: np.ndarray) -> str:
        # grid shape: (H, W), int8
        # -1 = unknown -> 128 (gray)
        # 0 = free -> 255 (white)
        # 100 = occupied -> 0 (black)
        img = np.zeros((grid.shape[0], grid.shape[1], 3), dtype=np.uint8)

        unknown = grid < 0
        img[unknown] = 128

        known = ~unknown
        values = np.clip(grid[known], 0, 100).astype(np.int16)
        brightness = (255 - (values * 255 // 100)).astype(np.uint8)
        img[known, 0] = brightness
        img[known, 1] = brightness
        img[known, 2] = brightness

        # Flip vertically so that world y-up corresponds to image bottom-up
        img = np.flipud(img)

        pil_img = Image.fromarray(img)
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def _spin(self, executor: Any, shutdown_exc: type) -> None:
        try:
            executor.spin()
        except shutdown_exc:
            pass
        except Exception:
            LOGGER.exception("Map executor spin error")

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
