from __future__ import annotations

import threading
from typing import Any


_LOCK = threading.Lock()
_REFCOUNT = 0
_RCLPY: Any = None


def acquire_rclpy() -> Any:
    global _REFCOUNT, _RCLPY
    with _LOCK:
        if _RCLPY is None:
            import rclpy

            _RCLPY = rclpy
        if not _RCLPY.ok():
            _RCLPY.init(args=None)
        _REFCOUNT += 1
        return _RCLPY


def release_rclpy() -> None:
    global _REFCOUNT
    with _LOCK:
        if _RCLPY is None:
            return
        if _REFCOUNT > 0:
            _REFCOUNT -= 1
        if _REFCOUNT == 0 and _RCLPY.ok():
            _RCLPY.shutdown()
