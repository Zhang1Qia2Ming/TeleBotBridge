from __future__ import annotations

import logging
import threading
from typing import Any

from ..shared.exceptions import BridgeError, ValidationError
from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig
from .models import CommandShadow
from .state_adapter import StateAdapter
from .state_store import StateStore

LOGGER = logging.getLogger(__name__)


class RosBridge:
    """Owns the ROS2 node, subscription and publisher."""

    TASK_REPLY_ERRORS = {
        0x0001: ("policy_name_invalid", "policy_name is invalid"),
        0x0002: ("priority_rejected", "policy request was rejected due to priority"),
        0x0004: ("invalid_request", "task request is invalid"),
        0x0008: ("telebot_os_error", "Telebot_OS reported a server error"),
    }

    def __init__(self, config: AppConfig, state_adapter: StateAdapter, store: StateStore) -> None:
        self._config = config
        self._state_adapter = state_adapter
        self._store = store

        self._rclpy: Any = None
        self._node: Any = None
        self._executor: Any = None
        self._thread: threading.Thread | None = None
        self._publisher: Any = None
        self._task_client: Any = None
        self._walk_publisher: Any = None
        self._system_cmd_cls: Any = None
        self._system_state_cls: Any = None
        self._motor_cmd_cls: Any = None
        self._task_srv_cls: Any = None
        self._float32_multi_array_cls: Any = None
        self._started = False
        self._lock = threading.Lock()
        self._control_lock = threading.RLock()
        self._current_policy: str | None = None
        self._pending_policy: str | None = None
        self._walk_velocity = [0.0, 0.0, 0.0]
        self._walk_hold_active = False
        self._walk_mode = "idle"
        self._walk_zero_pending = False
        self._available = True
        self._availability_reason: str | None = None

    def start(self) -> None:
        cleanup: tuple[Any, Any, threading.Thread | None, bool, bool] | None = None
        with self._lock:
            if self._started:
                return
            try:
                from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
                from std_msgs.msg import Float32MultiArray
                from user_msg.msg import SystemCmd, SystemState
                from user_msg.srv import Task

                rclpy = acquire_rclpy()
                self._rclpy = rclpy
                self._system_cmd_cls = SystemCmd
                self._system_state_cls = SystemState
                self._motor_cmd_cls = __import__("user_msg.msg", fromlist=["MotorCmd"]).MotorCmd
                self._task_srv_cls = Task
                self._float32_multi_array_cls = Float32MultiArray

                self._node = rclpy.create_node(self._config.ros.node_name)
                qos_depth = self._config.ros.qos_depth
                self._publisher = self._node.create_publisher(
                    self._system_cmd_cls, self._config.ros.system_cmd_topic, qos_depth
                )
                self._node.create_subscription(
                    self._system_state_cls,
                    self._config.ros.system_state_topic,
                    self._on_system_state,
                    qos_depth,
                )
                self._task_client = self._node.create_client(self._task_srv_cls, self._config.control.task_service)
                self._walk_publisher = self._node.create_publisher(
                    self._float32_multi_array_cls, self._config.control.walk_velocity_topic, qos_depth
                )
                rate_hz = max(self._config.control.walk_command_rate_hz, 0.1)
                self._node.create_timer(1.0 / rate_hz, self._on_walk_timer)

                self._executor = MultiThreadedExecutor(num_threads=2)
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin_executor,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                )
                self._thread.start()
                self._started = True
                self._available = True
                self._availability_reason = None
            except Exception as exc:  # pragma: no cover - exercised in ROS env
                self._available = False
                self._availability_reason = str(exc)
                cleanup = self._detach_resources_locked()
                LOGGER.exception("ROS bridge is unavailable")
            else:
                LOGGER.info("ROS bridge started")
                return

        if cleanup is not None:
            self._cleanup_resources(*cleanup)

    def stop(self) -> None:
        with self._lock:
            cleanup = self._detach_resources_locked()
        if cleanup is None:
            return
        executor, node, thread, had_rclpy, was_started = cleanup
        self._cleanup_resources(executor, node, thread, had_rclpy, was_started)
        if was_started:
            LOGGER.info("ROS bridge stopped")

    def publish_shadow(self, shadow: CommandShadow) -> dict[str, int] | None:
        self._ensure_started()
        if self._publisher is None or self._node is None:
            raise RuntimeError("ROS bridge publisher is not initialized")

        msg = self._system_cmd_cls()
        msg.stamp = self._node.get_clock().now().to_msg()
        msg.motor_cmds = []
        for item in shadow.motor_cmds:
            motor_cmd = self._motor_cmd_cls()
            motor_cmd.position = float(item.position)
            motor_cmd.velocity = float(item.velocity)
            motor_cmd.effort = float(item.effort)
            motor_cmd.kp = float(item.kp)
            motor_cmd.kd = float(item.kd)
            msg.motor_cmds.append(motor_cmd)
        msg.pos_cmds = [float(value) for value in shadow.pos_cmds]
        msg.direct_cmds = [int(value) for value in shadow.direct_cmds]
        self._publisher.publish(msg)
        return {"sec": int(msg.stamp.sec), "nanosec": int(msg.stamp.nanosec)}

    def switch_policy(self, policy_name: str, policy_context: str = "") -> dict[str, Any]:
        self._ensure_started()
        if self._task_client is None:
            raise RuntimeError("ROS bridge task client is not initialized")

        if not self._task_client.wait_for_service(timeout_sec=1.0):
            raise BridgeError(
                f"Task service unavailable: {self._config.control.task_service}",
                code="service_unavailable",
            )

        request = self._task_srv_cls.Request()
        request.policy_name = policy_name
        request.policy_context = policy_context
        request.source = int(self._config.control.task_request_source)
        request.mode = int(self._config.control.task_request_mode)

        future = self._task_client.call_async(request)
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        if not done.wait(timeout=1.5):
            raise BridgeError("Timed out waiting for Telebot_OS task service", code="service_timeout")

        try:
            response = future.result()
        except Exception as exc:
            raise BridgeError("Task service call failed", code="service_failed") from exc
        if response is None:
            raise BridgeError("Task service returned no response", code="service_failed")

        reply = int(response.reply)
        result = self._decode_task_reply(policy_name, reply)
        if result["status"] == "accepted":
            with self._control_lock:
                self._current_policy = policy_name
                self._pending_policy = None
                if policy_name not in self._config.control.walk_policies:
                    self._set_walk_idle_locked(publish_zero_once=True)
        elif result["status"] == "queued":
            with self._control_lock:
                self._pending_policy = policy_name
        else:
            with self._control_lock:
                self._pending_policy = None
        return result

    def set_walk_velocity(self, vx: float, vy: float, vz: float, mode: str = "once") -> dict[str, Any]:
        self._ensure_started()
        if self._walk_publisher is None:
            raise RuntimeError("ROS bridge walk publisher is not initialized")

        velocity = (float(vx), float(vy), float(vz))
        with self._control_lock:
            current_policy = self._current_policy
            if current_policy not in self._config.control.walk_policies:
                raise ValidationError(
                    f"walk velocity is only available when one of {self._config.control.walk_policies} is active"
                )
            self._walk_velocity = [velocity[0], velocity[1], velocity[2]]

            if mode == "once":
                self._walk_hold_active = False
                self._walk_mode = "idle"
                self._walk_zero_pending = False
            elif velocity == (0.0, 0.0, 0.0):
                self._walk_hold_active = False
                self._walk_mode = "idle"
                self._walk_zero_pending = False
            else:
                self._walk_hold_active = True
                self._walk_mode = "hold"
                self._walk_zero_pending = False

        self._publish_walk_velocity(*velocity)
        response = {
            "current_policy": current_policy,
            "mode": mode,
            "hold_active": self._walk_hold_active,
            "walk_velocity": {"vx": velocity[0], "vy": velocity[1], "vz": velocity[2]},
        }
        if mode == "once":
            response["timeout_sec"] = self._config.control.walk_command_timeout_sec
        return response

    def get_control_state(self) -> dict[str, Any]:
        with self._control_lock:
            return {
                "current_policy": self._current_policy,
                "pending_policy": self._pending_policy,
                "walk_mode": self._walk_mode,
                "walk_hold_active": self._walk_hold_active,
                "walk_velocity": {
                    "vx": self._walk_velocity[0],
                    "vy": self._walk_velocity[1],
                    "vz": self._walk_velocity[2],
                },
                "walk_enabled": self._current_policy in self._config.control.walk_policies,
            }

    @property
    def is_started(self) -> bool:
        return self._started

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def availability_reason(self) -> str | None:
        return self._availability_reason

    def _on_system_state(self, msg: Any) -> None:
        try:
            snapshot = self._state_adapter.from_system_state(msg)
            self._store.update_state(snapshot)
        except Exception:
            LOGGER.exception("Failed to adapt system state")

    def _decode_task_reply(self, policy_name: str, reply: int) -> dict[str, Any]:
        error_bits = reply & 0x000F
        if error_bits:
            codes = []
            messages = []
            for bitmask, (code, message) in self.TASK_REPLY_ERRORS.items():
                if error_bits & bitmask:
                    codes.append(code)
                    messages.append(message)
            return {
                "policy_name": policy_name,
                "reply": reply,
                "status": "error",
                "code": ",".join(codes) if codes else "task_rejected",
                "message": "; ".join(messages) if messages else "task request was rejected",
            }

        queue_position = reply >> 8
        return {
            "policy_name": policy_name,
            "reply": reply,
            "status": "queued" if queue_position > 0 else "accepted",
            "queue_position": queue_position,
            "message": "policy request accepted",
        }

    def _on_walk_timer(self) -> None:
        try:
            with self._control_lock:
                current_policy = self._current_policy
                if current_policy in self._config.control.walk_policies and self._walk_hold_active:
                    velocity = tuple(self._walk_velocity)
                    should_publish = True
                elif self._walk_zero_pending:
                    velocity = (0.0, 0.0, 0.0)
                    should_publish = True
                    self._walk_zero_pending = False
                else:
                    should_publish = False
            if should_publish:
                self._publish_walk_velocity(*velocity)
        except Exception:
            LOGGER.exception("Failed to publish walk velocity")

    def _publish_walk_velocity(self, vx: float, vy: float, vz: float) -> None:
        if self._walk_publisher is None:
            raise RuntimeError("Walk velocity publisher is not initialized")
        msg = self._float32_multi_array_cls()
        msg.data = [float(vx), float(vy), float(vz)]
        self._walk_publisher.publish(msg)

    def _set_walk_idle_locked(self, *, publish_zero_once: bool) -> None:
        self._walk_velocity = [0.0, 0.0, 0.0]
        self._walk_hold_active = False
        self._walk_mode = "idle"
        self._walk_zero_pending = publish_zero_once

    def _ensure_started(self) -> None:
        if self._started:
            return
        if self._availability_reason:
            raise BridgeError(f"ROS bridge is unavailable: {self._availability_reason}", code="ros_unavailable")
        raise BridgeError("ROS bridge is not started", code="ros_not_started")

    def _detach_resources_locked(self) -> tuple[Any, Any, threading.Thread | None, bool, bool] | None:
        executor = self._executor
        node = self._node
        thread = self._thread
        had_rclpy = self._rclpy is not None
        was_started = self._started
        if executor is None and node is None and thread is None and not had_rclpy:
            self._started = False
            return None
        self._executor = None
        self._node = None
        self._thread = None
        self._publisher = None
        self._task_client = None
        self._walk_publisher = None
        self._rclpy = None
        self._started = False
        return executor, node, thread, had_rclpy, was_started

    def _cleanup_resources(
        self,
        executor: Any,
        node: Any,
        thread: threading.Thread | None,
        had_rclpy: bool,
        was_started: bool,
    ) -> None:
        if executor is not None:
            try:
                executor.shutdown()
            except Exception:
                log_message = "Failed to shut down ROS executor during stop" if was_started else (
                    "Failed to shut down ROS executor after startup error"
                )
                LOGGER.exception(log_message)
        if thread is not None:
            thread.join(timeout=2.0)
        if node is not None:
            try:
                node.destroy_node()
            except Exception:
                log_message = "Failed to destroy ROS node during stop" if was_started else (
                    "Failed to destroy ROS node after startup error"
                )
                LOGGER.exception(log_message)
        if had_rclpy:
            try:
                release_rclpy()
            except Exception:
                log_message = "Failed to release rclpy during stop" if was_started else (
                    "Failed to release rclpy after startup error"
                )
                LOGGER.exception(log_message)

    def _spin_executor(self, executor: Any, external_shutdown_exception: type[BaseException]) -> None:
        try:
            executor.spin()
        except external_shutdown_exception:
            return
        except Exception:
            LOGGER.exception("ROS bridge executor crashed")
