from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError as PydanticValidationError

from ...bootstrap.container import get_container
from ...shared.exceptions import BridgeError, ValidationError
from ..errors import send_ws_error
from ..schemas.control import (
    CommandAck,
    PublishCommandRequest,
    RobotAck,
    SetWalkVelocityRequest,
    StartRobotRequest,
    StopRobotRequest,
    SubscribeStateRequest,
    SwitchPolicyRequest,
    WalkAck,
    PolicyAck,
)

LOGGER = logging.getLogger(__name__)
router = APIRouter()


@router.websocket("/ws/robot")
async def robot_ws(websocket: WebSocket) -> None:
    container = get_container(websocket.app)
    await websocket.accept()
    subscription = container.command_adapter.parse_subscription(
        {"rate_hz": 0, "sections": ["motors", "imus", "positions"], "names": {}}
    )
    sender_task = asyncio.create_task(_sender_loop(websocket, container.store, subscription))
    await websocket.send_json(container.store.get_state_payload(subscription, message_type="state_snapshot"))

    try:
        while True:
            try:
                raw = await websocket.receive_text()
                message = json.loads(raw)
                if not isinstance(message, dict):
                    raise ValidationError("WebSocket payload must be an object")

                msg_type = message.get("type")
                if msg_type == "subscribe_state":
                    parsed = SubscribeStateRequest.model_validate(message)
                    subscription = container.command_adapter.parse_subscription(
                        parsed.model_dump(exclude_none=True)
                    )
                    sender_task.cancel()
                    await _wait_cancel(sender_task)
                    sender_task = asyncio.create_task(_sender_loop(websocket, container.store, subscription))
                    await websocket.send_json(
                        container.store.get_state_payload(subscription, message_type="state_snapshot")
                    )
                    continue

                if msg_type == "publish_cmd":
                    parsed = PublishCommandRequest.model_validate(message)
                    command = container.command_adapter.parse_publish_command(
                        parsed.model_dump(exclude_none=True)
                    )
                    ack = container.command_service.safe_publish_command(command)
                    await websocket.send_json(CommandAck.model_validate(ack).to_payload())
                    continue

                if msg_type == "switch_policy":
                    parsed = SwitchPolicyRequest.model_validate(message)
                    command = container.command_adapter.parse_policy_switch(
                        parsed.model_dump(exclude_none=True)
                    )
                    ack = await container.command_service.safe_switch_policy(command)
                    policy_ack = PolicyAck.model_validate(ack)
                    await websocket.send_json(
                        policy_ack.model_dump(
                            exclude_none=False,
                            exclude={"error"} if policy_ack.error is None else None,
                        )
                    )
                    continue

                if msg_type == "set_walk_velocity":
                    parsed = SetWalkVelocityRequest.model_validate(message)
                    command = container.command_adapter.parse_walk_velocity(
                        parsed.model_dump(exclude_none=True)
                    )
                    ack = container.command_service.safe_set_walk_velocity(command)
                    await websocket.send_json(WalkAck.model_validate(ack).to_payload())
                    continue

                if msg_type == "start_robot":
                    parsed = StartRobotRequest.model_validate(message)
                    command = container.command_adapter.parse_start_robot(
                        parsed.model_dump(exclude_none=True)
                    )
                    ack = await container.command_service.safe_start_robot(command)
                    await websocket.send_json(
                        RobotAck.model_validate(ack).model_dump(
                            exclude_none=False,
                            exclude={"error"} if ack.get("error") is None else None,
                        )
                    )
                    continue

                if msg_type == "stop_robot":
                    parsed = StopRobotRequest.model_validate(message)
                    command = container.command_adapter.parse_stop_robot(
                        parsed.model_dump(exclude_none=True)
                    )
                    ack = await container.command_service.safe_stop_robot(command)
                    await websocket.send_json(
                        RobotAck.model_validate(ack).model_dump(
                            exclude_none=False,
                            exclude={"error"} if ack.get("error") is None else None,
                        )
                    )
                    continue

                raise ValidationError(f"Unknown message type: {msg_type}")
            except json.JSONDecodeError as exc:
                await send_ws_error(websocket, ValidationError(f"Invalid JSON payload: {exc.msg}"))
            except PydanticValidationError as exc:
                await send_ws_error(websocket, ValidationError(str(exc.errors()[0]["msg"])))
            except BridgeError as exc:
                await send_ws_error(websocket, exc)
        # pragma: no cover
    except WebSocketDisconnect:
        LOGGER.info("WebSocket disconnected")
    except Exception:
        LOGGER.exception("Unexpected websocket failure")
        await send_ws_error(websocket, BridgeError("Unexpected server error"))
    finally:
        sender_task.cancel()
        await _wait_cancel(sender_task)


async def _sender_loop(websocket: WebSocket, store: Any, subscription: Any) -> None:
    last_version = store.state_version
    loop = asyncio.get_running_loop()
    next_emit_at = 0.0
    while True:
        if subscription.rate_hz <= 0:
            await asyncio.sleep(3600)
            continue

        min_interval = 1.0 / subscription.rate_hz
        wait_timeout = min(max(min_interval, 0.05), 0.25)
        next_version = await asyncio.to_thread(
            store.wait_for_state_change,
            last_version,
            wait_timeout,
        )
        if next_version <= last_version:
            continue
        delay = next_emit_at - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        last_version = next_version
        await websocket.send_json(store.get_state_payload(subscription, message_type="state_update"))
        next_emit_at = loop.time() + min_interval


async def _wait_cancel(task: asyncio.Task[Any]) -> None:
    try:
        await task
    except asyncio.CancelledError:
        pass
