from __future__ import annotations

import importlib
import logging
import threading
import time
from typing import Any, Callable, TypeVar

from ..shared.ros_context import acquire_rclpy, release_rclpy
from ..shared.types import AppConfig
from .models import ObserveMessageEvent, RuntimeTopicSnapshot

LOGGER = logging.getLogger(__name__)
_RUNTIME_TASK_TIMEOUT_SEC = 5.0
_ResultT = TypeVar("_ResultT")


class ObserveRuntime:
    def start(self, on_message: Callable[[ObserveMessageEvent], None]) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def get_topics_snapshot(self) -> list[RuntimeTopicSnapshot]:
        raise NotImplementedError

    def set_active_topics(self, topic_types: dict[str, str]) -> None:
        raise NotImplementedError

    def resolve_message_class(self, type_name: str) -> Any:
        raise NotImplementedError

    @property
    def is_available(self) -> bool:
        raise NotImplementedError

    @property
    def availability_reason(self) -> str | None:
        raise NotImplementedError


class NullObserveRuntime(ObserveRuntime):
    def __init__(self, reason: str) -> None:
        self._reason = reason

    def start(self, on_message: Callable[[ObserveMessageEvent], None]) -> None:
        return

    def stop(self) -> None:
        return

    def get_topics_snapshot(self) -> list[RuntimeTopicSnapshot]:
        return []

    def set_active_topics(self, topic_types: dict[str, str]) -> None:
        return

    def resolve_message_class(self, type_name: str) -> Any:
        raise RuntimeError(self._reason)

    @property
    def is_available(self) -> bool:
        return False

    @property
    def availability_reason(self) -> str | None:
        return self._reason


class RclpyObserveRuntime(ObserveRuntime):
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._node: Any = None
        self._executor: Any = None
        self._thread: threading.Thread | None = None
        self._rclpy: Any = None
        self._lock = threading.RLock()
        self._on_message: Callable[[ObserveMessageEvent], None] | None = None
        self._subscriptions: dict[str, Any] = {}
        self._message_classes: dict[str, Any] = {}
        self._serialize_message: Callable[[Any], bytes] | None = None
        self._available = True
        self._availability_reason: str | None = None

    def start(self, on_message: Callable[[ObserveMessageEvent], None]) -> None:
        with self._lock:
            if self._node is not None:
                return
            self._on_message = on_message
            try:
                from rclpy.executors import ExternalShutdownException, SingleThreadedExecutor
                from rclpy.serialization import serialize_message

                self._rclpy = acquire_rclpy()
                self._serialize_message = serialize_message
                self._node = self._rclpy.create_node(self._config.observe.node_name)
                # Keep all observe node work on one executor thread so subscription
                # churn and graph introspection do not race with message callbacks.
                self._executor = SingleThreadedExecutor()
                self._executor.add_node(self._node)
                self._thread = threading.Thread(
                    target=self._spin_executor,
                    args=(self._executor, ExternalShutdownException),
                    daemon=True,
                )
                self._thread.start()
                self._available = True
                self._availability_reason = None
            except Exception as exc:  # pragma: no cover - exercised in ROS env
                self._available = False
                self._availability_reason = str(exc)
                self.stop()

    def stop(self) -> None:
        with self._lock:
            executor = self._executor
            node = self._node
            thread = self._thread
            had_rclpy = self._rclpy is not None
        if executor is None and node is None and not had_rclpy:
            return
        if executor is not None and node is not None and thread is not None and thread.is_alive():
            try:
                self._run_on_executor(self._clear_subscriptions_on_executor)
            except Exception:
                LOGGER.exception("Failed to clear observe subscriptions on executor")
        with self._lock:
            self._subscriptions.clear()
            self._executor = None
            self._node = None
            self._thread = None
            self._rclpy = None
            self._on_message = None
            self._serialize_message = None
        if executor is not None:
            executor.shutdown()
        if thread is not None:
            thread.join(timeout=2.0)
        if node is not None:
            node.destroy_node()
        if had_rclpy:
            release_rclpy()

    def get_topics_snapshot(self) -> list[RuntimeTopicSnapshot]:
        with self._lock:
            if self._node is None:
                return []
        return self._run_on_executor(self._get_topics_snapshot_on_executor)

    def set_active_topics(self, topic_types: dict[str, str]) -> None:
        with self._lock:
            executor = self._executor
            if self._node is None or executor is None:
                return
            task = executor.create_task(lambda: self._set_active_topics_on_executor(dict(topic_types)))
        task.add_done_callback(self._handle_background_task_done)

    def resolve_message_class(self, type_name: str) -> Any:
        with self._lock:
            if type_name in self._message_classes:
                return self._message_classes[type_name]
            message_cls = _resolve_message_class(type_name)
            self._message_classes[type_name] = message_cls
            return message_cls

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def availability_reason(self) -> str | None:
        return self._availability_reason

    def _run_on_executor(self, callback: Callable[[], _ResultT]) -> _ResultT:
        with self._lock:
            executor = self._executor
            if executor is None:
                raise RuntimeError("Observe runtime is not started")
            task = executor.create_task(callback)
        done = threading.Event()
        task.add_done_callback(lambda _: done.set())
        if not done.wait(timeout=_RUNTIME_TASK_TIMEOUT_SEC):
            raise RuntimeError("Observe runtime executor task timed out")
        if task.cancelled():
            raise RuntimeError("Observe runtime executor task was cancelled")
        exception = task.exception()
        if exception is not None:
            raise exception
        return task.result()

    def _spin_executor(self, executor: Any, external_shutdown_exception: type[BaseException]) -> None:
        try:
            executor.spin()
        except external_shutdown_exception:
            return
        except Exception:
            LOGGER.exception("Observe runtime executor crashed")

    def _get_topics_snapshot_on_executor(self) -> list[RuntimeTopicSnapshot]:
        with self._lock:
            if self._node is None:
                return []
            raw_topics = self._node.get_topic_names_and_types()
            snapshots: list[RuntimeTopicSnapshot] = []
            for name, type_names in raw_topics:
                try:
                    infos = self._node.get_publishers_info_by_topic(name)
                except Exception:
                    infos = []
                snapshots.append(
                    RuntimeTopicSnapshot(
                        name=name,
                        type_names=list(type_names),
                        publisher_count=len(infos),
                        qos_summary=_format_qos_summary(infos),
                        hidden=_is_hidden_topic(name),
                    )
                )
            return snapshots

    def _clear_subscriptions_on_executor(self) -> None:
        with self._lock:
            if self._node is None:
                return
            for subscription in list(self._subscriptions.values()):
                try:
                    self._node.destroy_subscription(subscription)
                except Exception:
                    LOGGER.exception("Failed to destroy observe subscription")
            self._subscriptions.clear()

    def _set_active_topics_on_executor(self, topic_types: dict[str, str]) -> None:
        with self._lock:
            if self._node is None:
                return
            desired = set(topic_types.keys())
            current = set(self._subscriptions.keys())
            for topic_name in current - desired:
                subscription = self._subscriptions.pop(topic_name, None)
                if subscription is not None:
                    self._node.destroy_subscription(subscription)
            for topic_name in desired - current:
                type_name = topic_types[topic_name]
                message_cls = self.resolve_message_class(type_name)

                def raw_callback(payload: Any, *, _topic=topic_name, _type=type_name, _cls=message_cls) -> None:
                    if self._on_message is None:
                        return
                    self._on_message(
                        ObserveMessageEvent(
                            topic=_topic,
                            type_name=_type,
                            received_ns=time.time_ns(),
                            raw_bytes=_coerce_bytes(payload),
                            message_obj=None,
                            message_cls=_cls,
                        )
                    )

                def message_callback(message: Any, *, _topic=topic_name, _type=type_name, _cls=message_cls) -> None:
                    if self._on_message is None:
                        return
                    raw_bytes: bytes | None = None
                    if self._serialize_message is not None:
                        try:
                            raw_bytes = _coerce_bytes(self._serialize_message(message))
                        except Exception:
                            LOGGER.exception("Failed to serialize observe message for %s", _topic)
                    self._on_message(
                        ObserveMessageEvent(
                            topic=_topic,
                            type_name=_type,
                            received_ns=time.time_ns(),
                            raw_bytes=raw_bytes,
                            message_obj=message,
                            message_cls=_cls,
                        )
                    )

                try:
                    subscription = self._node.create_subscription(
                        message_cls,
                        topic_name,
                        raw_callback,
                        self._config.ros.qos_depth,
                        raw=True,
                    )
                except TypeError:  # pragma: no cover - depends on ROS distro
                    subscription = self._node.create_subscription(
                        message_cls,
                        topic_name,
                        message_callback,
                        self._config.ros.qos_depth,
                    )
                self._subscriptions[topic_name] = subscription

    def _handle_background_task_done(self, task: Any) -> None:
        try:
            task.result()
        except Exception:
            LOGGER.exception("Failed to update observe subscriptions")


def _resolve_message_class(type_name: str) -> Any:
    try:
        from rosidl_runtime_py.utilities import get_message

        return get_message(type_name)
    except Exception:
        module_name, _, class_name = type_name.rpartition("/")
        if not module_name or not class_name:
            raise RuntimeError(f"Unsupported ROS message type: {type_name}")
        module = importlib.import_module(module_name.replace("/", "."))
        return getattr(module, class_name)


def _format_qos_summary(infos: list[Any]) -> str:
    if not infos:
        return "publishers=0"
    qos_profile = getattr(infos[0], "qos_profile", None)
    if qos_profile is None:
        return f"publishers={len(infos)}"
    reliability = getattr(getattr(qos_profile, "reliability", None), "name", "unknown").lower()
    durability = getattr(getattr(qos_profile, "durability", None), "name", "unknown").lower()
    depth = getattr(qos_profile, "depth", "n/a")
    return f"publishers={len(infos)}, {reliability}, {durability}, depth={depth}"


def _is_hidden_topic(topic_name: str) -> bool:
    return any(segment.startswith("_") for segment in topic_name.split("/") if segment)


def _coerce_bytes(payload: Any) -> bytes | None:
    if payload is None:
        return None
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, bytearray):
        return bytes(payload)
    if isinstance(payload, memoryview):
        return payload.tobytes()
    if hasattr(payload, "buffer"):
        try:
            return bytes(payload.buffer)
        except Exception:
            return None
    try:
        return bytes(payload)
    except Exception:
        return None
