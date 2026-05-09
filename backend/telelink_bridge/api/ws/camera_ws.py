from __future__ import annotations

import asyncio

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from ...bootstrap.container import get_container

router = APIRouter()

_VALID_STREAMS = frozenset({"color", "fisheye0", "fisheye1"})


@router.websocket("/ws/camera/{stream_name}")
async def camera_ws(websocket: WebSocket, stream_name: str) -> None:
    if stream_name not in _VALID_STREAMS:
        await websocket.close(code=4004)
        return

    container = get_container(websocket.app)
    await websocket.accept()

    interval = 1.0 / container.config.camera.max_fps
    try:
        while True:
            frame = container.camera_service.get_latest_frame(stream_name)
            if frame is not None:
                await websocket.send_bytes(frame)
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
