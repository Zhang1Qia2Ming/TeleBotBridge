from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse

from ...bootstrap.container import get_container

router = APIRouter()
DEBUG_PAGE_PATH = Path(__file__).resolve().parents[2] / "static" / "debug.html"


@router.get("/")
async def debug_page() -> FileResponse:
    return FileResponse(DEBUG_PAGE_PATH)


@router.get("/debug")
async def debug_page_alias() -> FileResponse:
    return FileResponse(DEBUG_PAGE_PATH)


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, Any]:
    container = get_container(request.app)
    payload: dict[str, Any] = {
        "status": "ok",
        "ros_bridge_started": bool(getattr(container.ros_bridge, "is_started", False)),
        "ros_bridge_available": bool(getattr(container.ros_bridge, "is_available", True)),
        "ros_bridge_reason": getattr(container.ros_bridge, "availability_reason", None),
        "counts": {
            "motors": len(container.config.motors),
            "imus": len(container.config.imus),
            "positions": len(container.config.positions),
            "direct": len(container.config.direct),
        },
        "control": container.control_query_service.get_control_state(),
        "observe": container.observe_service.get_status(),
    }

    # Native C++ backend status
    native_mgr = container.native_process_manager
    if native_mgr is not None:
        payload["native"] = native_mgr.get_status()
    else:
        payload["native"] = {"enabled": False}

    return payload


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    container = get_container(request.app)
    observe_status = container.observe_service.get_status()
    storage_root = Path(observe_status.get("storage_root", "."))
    storage_ready = storage_root.exists() and os.access(storage_root, os.W_OK)
    ros_ready = bool(getattr(container.ros_bridge, "is_started", False))
    observe_ready = (not container.config.observe.enabled) or bool(observe_status.get("available"))

    # Native readiness check
    native_ready = True
    native_mgr = container.native_process_manager
    if native_mgr is not None:
        native_ready = native_mgr.connected

    ready = ros_ready and observe_ready and storage_ready and native_ready
    payload = {
        "status": "ready" if ready else "not_ready",
        "checks": {
            "ros_bridge_started": ros_ready,
            "observe_available": observe_ready,
            "storage_writable": storage_ready,
            "native_connected": native_ready,
        },
    }
    return JSONResponse(status_code=200 if ready else 503, content=payload)
