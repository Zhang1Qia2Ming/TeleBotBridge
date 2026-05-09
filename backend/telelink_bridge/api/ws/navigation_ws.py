from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws/navigation")
async def navigation_ws(websocket: WebSocket) -> None:
    """Stub endpoint — reserved for robot pose and map data."""
    await websocket.accept()
    await websocket.send_text(json.dumps({"type": "navigation_hello", "status": "stub"}))
    try:
        while True:
            await asyncio.sleep(3600)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
