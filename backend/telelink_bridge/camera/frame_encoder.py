from __future__ import annotations

from typing import Any

import cv2
import numpy as np

# Maps ROS2 image encoding to (numpy dtype, channels).
# rgb8/rgba8 are stored R-first in memory; we convert to BGR for cv2.imencode.
_ENCODING_MAP: dict[str, tuple[Any, int]] = {
    "rgb8":   (np.uint8,   3),
    "bgr8":   (np.uint8,   3),
    "rgba8":  (np.uint8,   4),
    "bgra8":  (np.uint8,   4),
    "mono8":  (np.uint8,   1),
    "8uc1":   (np.uint8,   1),
    "8uc3":   (np.uint8,   3),
    "8uc4":   (np.uint8,   4),
    "mono16": (np.uint16,  1),
    "16uc1":  (np.uint16,  1),
    "32fc1":  (np.float32, 1),
}


def encode_image_msg(msg: Any, quality: int = 75) -> bytes | None:
    """Convert a sensor_msgs/Image ROS2 message to JPEG bytes.

    Handles common encodings via a numpy dtype mapping table.
    Returns None if the encoding is unknown or encoding fails.
    """
    try:
        encoding = getattr(msg, "encoding", "bgr8").lower()
        entry = _ENCODING_MAP.get(encoding)
        if entry is None:
            return None

        dtype, channels = entry
        arr = np.frombuffer(bytes(msg.data), dtype=dtype).reshape(
            (msg.height, msg.width, channels) if channels > 1 else (msg.height, msg.width)
        )

        if encoding == "rgb8":
            arr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        elif encoding == "rgba8":
            arr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
        elif encoding == "bgra8":
            arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
        elif encoding in ("mono16", "16uc1"):
            # Normalize 16-bit to 8-bit for JPEG encoding
            arr = (arr >> 8).astype(np.uint8)
        elif encoding == "32fc1":
            mn, mx = arr.min(), arr.max()
            if mx > mn:
                arr = ((arr - mn) / (mx - mn) * 255).astype(np.uint8)
            else:
                arr = np.zeros_like(arr, dtype=np.uint8)

        ok, buf = cv2.imencode(".jpg", arr, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return bytes(buf) if ok else None
    except Exception:
        return None
