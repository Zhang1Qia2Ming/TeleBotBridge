from __future__ import annotations

import asyncio
import json
import logging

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


@router.websocket("/ws/navigation")
async def navigation_ws(websocket: WebSocket) -> None:
    container = get_container(websocket.app)
    await websocket.accept()

    map_service = getattr(container, "map_service", None)
    last_version = -1

    try:
        # Send cached map immediately on connect so the client doesn't wait
        if map_service is not None:
            last_version = await _send_map_if_changed(websocket, map_service, last_version)

        while True:
            sleep_interval = 1.0
            if map_service is not None:
                sleep_interval = 1.0 / max(container.config.map.max_fps, 0.1)
            await asyncio.sleep(sleep_interval)

            if map_service is None:
                continue

            last_version = await _send_map_if_changed(websocket, map_service, last_version)
    except WebSocketDisconnect:
        pass
    except Exception:
        LOGGER.exception("Navigation websocket error")
