#!/usr/bin/env python3
"""Publish a local video file to ROS2 camera topics for testing the video pipeline.

Usage:
    python3 tools/mock_video_publisher.py [VIDEO_FILE] [--fps FPS]

If VIDEO_FILE is omitted, the first mp4/avi/mkv found in resources/ is used.
The same video is published to all three camera topics simultaneously.

Topics published:
    /camera/image_color        (color stream)
    /camera/fisheye0/image_raw (fisheye 0)
    /camera/fisheye1/image_raw (fisheye 1)
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import time

import cv2
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image

_TOPICS = [
    "/camera/image_color",
    "/camera/fisheye0/image_raw",
    "/camera/fisheye1/image_raw",
]

_RESOURCES_DIR = os.path.join(os.path.dirname(__file__), "..", "resources")


def _find_video() -> str | None:
    for ext in ("mp4", "avi", "mkv", "MP4", "AVI", "MKV"):
        matches = glob.glob(os.path.join(_RESOURCES_DIR, f"*.{ext}"))
        if matches:
            return matches[0]
    return None


def _make_image_msg(frame: cv2.Mat, stamp: rclpy.time.Time) -> Image:
    msg = Image()
    msg.header.stamp = stamp.to_msg()
    msg.height = frame.shape[0]
    msg.width = frame.shape[1]
    msg.encoding = "bgr8"
    msg.is_bigendian = False
    msg.step = frame.shape[1] * 3
    msg.data = frame.tobytes()
    return msg


class MockVideoPublisher(Node):
    def __init__(self, video_path: str, fps: float) -> None:
        super().__init__("mock_video_publisher")
        self._cap = cv2.VideoCapture(video_path)
        if not self._cap.isOpened():
            self.get_logger().error(f"Cannot open video: {video_path}")
            sys.exit(1)

        self._publishers = [
            self.create_publisher(Image, topic, 10) for topic in _TOPICS
        ]
        self._interval = 1.0 / fps
        self._timer = self.create_timer(self._interval, self._publish_frame)
        self.get_logger().info(
            f"Publishing {video_path} → {_TOPICS} at {fps:.1f} fps"
        )

    def _publish_frame(self) -> None:
        ret, frame = self._cap.read()
        if not ret:
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = self._cap.read()
            if not ret:
                return

        stamp = self.get_clock().now()
        msg = _make_image_msg(frame, stamp)
        for pub in self._publishers:
            pub.publish(msg)

    def destroy_node(self) -> None:
        self._cap.release()
        super().destroy_node()


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish local video to ROS2 camera topics")
    parser.add_argument("video", nargs="?", help="Path to video file")
    parser.add_argument("--fps", type=float, default=20.0, help="Publish rate in Hz (default: 20)")
    args = parser.parse_args()

    video_path = args.video
    if video_path is None:
        video_path = _find_video()
        if video_path is None:
            print(f"No video file found in {_RESOURCES_DIR}. Pass a path explicitly.")
            sys.exit(1)
        print(f"Using video: {video_path}")

    rclpy.init()
    node = MockVideoPublisher(video_path=video_path, fps=args.fps)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
