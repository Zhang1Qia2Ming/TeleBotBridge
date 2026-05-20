from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from ...bootstrap.container import get_container

LOGGER = logging.getLogger(__name__)
router = APIRouter()


async def _send_map_if_changed(websocket: WebSocket, map_service: Any, last_version: int) -> int:
    """Send cached map if version changed. Returns new last_version."""
    current_version = map_service.get_png_version()
    if current_version == last_version:
        return last_version

    png_base64 = map_service.get_map_image_base64()
    map_info = map_service.get_map_info()

    if png_base64:
        await websocket.send_text(
            json.dumps({
                "type": "map_image",
                "data": png_base64,
                "timestamp": current_version,
            })
        )

    if map_info:
        await websocket.send_text(
            json.dumps({
                "type": "map_info",
                **map_info,
            })
        )

    return current_version if png_base64 else last_version


async def _send_robot_pose(websocket: WebSocket, tf_service: Any) -> None:
    """Send latest robot pose if available."""
    pose = tf_service.get_robot_pose()
    if pose is None:
        return
    await websocket.send_text(
        json.dumps({
            "type": "robot_pose",
            **pose,
        })
    )


async def _send_path_if_changed(websocket: WebSocket, path_service: Any, last_version: int) -> int:
    """Send cached path if version changed. Returns new last_version."""
    path_data = path_service.get_path()
    if path_data is None:
        return last_version
    current_version = path_data["version"]
    if current_version == last_version:
        return last_version
    LOGGER.info(
        "Sending nav_path to websocket: %d points, version=%d",
        len(path_data["points"]),
        current_version,
    )
    await websocket.send_text(
        json.dumps({
            "type": "nav_path",
            "points": path_data["points"],
        })
    )
    return current_version


async def _sender_loop(websocket: WebSocket, container: Any) -> None:
    map_service = getattr(container, "map_service", None)
    tf_service = getattr(container, "tf_service", None)
    path_service = getattr(container, "path_service", None)
    last_map_version = -1
    last_path_version = -1

    # Send cached map immediately on connect
    if map_service is not None:
        last_map_version = await _send_map_if_changed(websocket, map_service, last_map_version)

    # Send current pose immediately on connect
    if tf_service is not None:
        await _send_robot_pose(websocket, tf_service)

    # Send cached path immediately on connect
    if path_service is not None:
        last_path_version = await _send_path_if_changed(websocket, path_service, last_path_version)

    while True:
        sleep_interval = 1.0
        if map_service is not None:
            sleep_interval = 1.0 / max(container.config.map.max_fps, 0.1)
        await asyncio.sleep(sleep_interval)

        if map_service is not None:
            last_map_version = await _send_map_if_changed(websocket, map_service, last_map_version)

        if tf_service is not None:
            await _send_robot_pose(websocket, tf_service)

        if path_service is not None:
            last_path_version = await _send_path_if_changed(websocket, path_service, last_path_version)


async def _receiver_loop(websocket: WebSocket, container: Any) -> None:
    while True:
        raw = await websocket.receive_text()
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            LOGGER.warning("Navigation WS received invalid JSON: %s", raw)
            continue

        if not isinstance(message, dict):
            LOGGER.warning("Navigation WS received non-object payload")
            continue

        msg_type = message.get("type")
        if msg_type == "set_initial_pose":
            nav_cmd = getattr(container, "nav_command_service", None)
            if nav_cmd is not None:
                try:
                    x = float(message.get("x", 0.0))
                    y = float(message.get("y", 0.0))
                    yaw = float(message.get("yaw", 0.0))
                    nav_cmd.publish_initial_pose(x, y, yaw)
                except Exception:
                    LOGGER.exception("Failed to handle set_initial_pose")
            else:
                LOGGER.warning("nav_command_service not available")
            continue

        if msg_type == "set_goal_pose":
            nav_cmd = getattr(container, "nav_command_service", None)
            if nav_cmd is not None:
                try:
                    x = float(message.get("x", 0.0))
                    y = float(message.get("y", 0.0))
                    yaw = float(message.get("yaw", 0.0))
                    nav_cmd.send_navigate_to_pose(x, y, yaw)
                except Exception:
                    LOGGER.exception("Failed to handle set_goal_pose")
            else:
                LOGGER.warning("nav_command_service not available")
            continue

        LOGGER.debug("Navigation WS received unknown message type: %s", msg_type)


async def _wait_cancel(task: asyncio.Task[Any]) -> None:
    try:
        await task
    except asyncio.CancelledError:
        pass


@router.websocket("/ws/navigation")
async def navigation_ws(websocket: WebSocket) -> None:
    container = get_container(websocket.app)
    await websocket.accept()

    sender_task = asyncio.create_task(_sender_loop(websocket, container))
    receiver_task = asyncio.create_task(_receiver_loop(websocket, container))

    try:
        done, pending = await asyncio.wait(
            [sender_task, receiver_task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        for task in done:
            if task.exception() is not None:
                raise task.exception()
    except WebSocketDisconnect:
        pass
    except Exception:
        LOGGER.exception("Navigation websocket error")
    finally:
        sender_task.cancel()
        receiver_task.cancel()
        await _wait_cancel(sender_task)
        await _wait_cancel(receiver_task)
