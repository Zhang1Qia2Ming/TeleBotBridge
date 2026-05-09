from __future__ import annotations

from fastapi import APIRouter, Request

from ...bootstrap.container import get_container

router = APIRouter()


@router.get("/config/meta")
async def config_meta(request: Request) -> dict:
    container = get_container(request.app)
    return container.control_query_service.get_config_meta()
