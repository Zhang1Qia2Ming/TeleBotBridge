from __future__ import annotations

from typing import Any

from fastapi import WebSocket
from fastapi.responses import JSONResponse

from ..shared.exceptions import BridgeError
from .schemas.common import ErrorEnvelope, ErrorInfo, WsErrorMessage


def json_error_response(exc: BridgeError, *, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorEnvelope(error=ErrorInfo(code=exc.code, message=str(exc))).to_payload(),
    )


def error_payload(exc: BridgeError) -> dict[str, Any]:
    return WsErrorMessage(error=ErrorInfo(code=exc.code, message=str(exc))).to_payload()


async def send_ws_error(websocket: WebSocket, exc: BridgeError) -> None:
    await websocket.send_json(error_payload(exc))
