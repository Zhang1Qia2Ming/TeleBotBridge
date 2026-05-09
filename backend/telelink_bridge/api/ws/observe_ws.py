from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError as PydanticValidationError

from ...bootstrap.container import get_container
from ...shared.exceptions import BridgeError, ValidationError
from ..errors import send_ws_error
from ..schemas.observe import (
    ObserveAppendMessage,
    ObserveHelloMessage,
    ObserveRecordingStateMessage,
    ObserveSnapshotMessage,
    ObserveTopicsChangedMessage,
    ObserveWarningMessage,
    ObserveWatchRequest,
)

LOGGER = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws/observe")
async def observe_ws(websocket: WebSocket) -> None:
    container = get_container(websocket.app)
    await websocket.accept()
    client_id = uuid.uuid4().hex
    watch_state: dict[str, Any] = {
        "watch": [],
        "window_sec": container.config.observe.default_live_window_sec,
        "max_points_per_field": container.config.observe.max_points_per_field,
        "dirty": True,
    }
    sender_task = asyncio.create_task(
        _observe_sender_loop(
            websocket,
            container.observe_service,
            watch_state,
            max_emit_rate_hz=container.config.observe.max_emit_rate_hz,
        )
    )
    observe_status = container.observe_service.get_status()
    await websocket.send_json(
        ObserveHelloMessage(
            server_time_ns=str(time.time_ns()),
            active_recording=container.observe_service.recordings.get_active_recording(),
            available=observe_status["available"],
            reason=observe_status["reason"],
        ).to_payload(exclude_none=False)
    )

    try:
        while True:
            try:
                raw = await websocket.receive_text()
                message = json.loads(raw)
                if not isinstance(message, dict):
                    raise ValidationError("WebSocket payload must be an object")
                parsed = ObserveWatchRequest.model_validate(message)
                watch_state["watch"] = [
                    {"topic": item.topic, "fields": [field.strip() for field in item.fields if field.strip()]}
                    for item in parsed.watch
                ]
                watch_state["window_sec"] = parsed.window_sec
                watch_state["max_points_per_field"] = parsed.max_points_per_field
                field_count = sum(len(item["fields"]) for item in watch_state["watch"])
                if field_count > container.config.observe.max_fields_per_client:
                    raise ValidationError(
                        f"observe watch exceeds max_fields_per_client={container.config.observe.max_fields_per_client}"
                    )
                watch_state["dirty"] = True
                container.observe_service.topic_catalog.set_client_watch(
                    client_id,
                    watch_state["watch"],
                )
            except json.JSONDecodeError as exc:
                await send_ws_error(websocket, ValidationError(f"Invalid JSON payload: {exc.msg}"))
            except PydanticValidationError as exc:
                await send_ws_error(websocket, ValidationError(str(exc.errors()[0]["msg"])))
            except BridgeError as exc:
                await send_ws_error(websocket, exc)
    except WebSocketDisconnect:
        LOGGER.info("Observe websocket disconnected")
    except Exception:
        LOGGER.exception("Unexpected observe websocket failure")
        await send_ws_error(websocket, BridgeError("Unexpected observe server error"))
    finally:
        container.observe_service.topic_catalog.clear_client_watch(client_id)
        sender_task.cancel()
        await _wait_cancel(sender_task)


async def _observe_sender_loop(
    websocket: WebSocket,
    observe_service: Any,
    watch_state: dict[str, Any],
    *,
    max_emit_rate_hz: float,
) -> None:
    cursors: dict[str, int] = {}
    versions = observe_service.topic_catalog.get_versions()
    topics_version = versions["topics"]
    recording_version = versions["recording"]
    warning_version = versions["warning"]
    live_version = versions.get("live", 0)
    min_emit_interval = 1.0 / max(max_emit_rate_hz, 1.0)
    wait_timeout = min(max(min_emit_interval, 0.1), 0.5)
    loop = asyncio.get_running_loop()
    next_live_emit_at = 0.0
    while True:
        if watch_state.get("dirty"):
            cursors = {}
            origin_ns, series, cursors = observe_service.live_series.get_live_series(
                watch=watch_state.get("watch", []),
                window_sec=int(watch_state.get("window_sec", 30)),
                max_points_per_field=int(watch_state.get("max_points_per_field", 1200)),
                since_ns_by_selector={},
            )
            await websocket.send_json(
                ObserveSnapshotMessage(origin_ns=origin_ns, series=series).to_payload()
            )
            watch_state["dirty"] = False
            next_live_emit_at = loop.time() + min_emit_interval
        else:
            versions = await asyncio.to_thread(
                observe_service.wait_for_change,
                {
                    "topics": topics_version,
                    "recording": recording_version,
                    "warning": warning_version,
                    "live": live_version,
                },
                wait_timeout,
            )
            if versions.get("live", 0) != live_version:
                delay = next_live_emit_at - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                origin_ns, series, next_cursors = observe_service.live_series.get_live_series(
                    watch=watch_state.get("watch", []),
                    window_sec=int(watch_state.get("window_sec", 30)),
                    max_points_per_field=int(watch_state.get("max_points_per_field", 1200)),
                    since_ns_by_selector=cursors,
                )
                cursors.update(next_cursors)
                live_version = versions.get("live", 0)
                if series:
                    await websocket.send_json(
                        ObserveAppendMessage(origin_ns=origin_ns, series=series).to_payload()
                    )
                    next_live_emit_at = loop.time() + min_emit_interval

        if versions["topics"] != topics_version:
            topics_version = versions["topics"]
            await websocket.send_json(ObserveTopicsChangedMessage().to_payload())

        if versions["recording"] != recording_version:
            recording_version = versions["recording"]
            await websocket.send_json(
                ObserveRecordingStateMessage(
                    active_recording=observe_service.recordings.get_active_recording()
                ).to_payload(exclude_none=False)
            )

        if versions["warning"] != warning_version:
            warnings = observe_service.topic_catalog.get_warnings_since(warning_version)
            warning_version = versions["warning"]
            for warning in warnings:
                await websocket.send_json(ObserveWarningMessage(warning=warning).to_payload())


async def _wait_cancel(task: asyncio.Task[Any]) -> None:
    try:
        await task
    except asyncio.CancelledError:
        pass
