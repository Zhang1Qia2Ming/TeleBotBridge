from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError

from ...bootstrap.container import get_container
from ...shared.exceptions import BridgeError, ValidationError
from ..schemas.common import ErrorInfo
from ..schemas.control import (
    ValidateCommandInvalidResponse,
    ValidateCommandRequest,
    ValidateCommandResponse,
)

LOGGER = logging.getLogger(__name__)
router = APIRouter()


@router.post("/commands/validate")
async def validate_command(request: Request, payload: Any = Body(...)) -> JSONResponse:
    container = get_container(request.app)
    request_id = str(payload.get("request_id", "")).strip() if isinstance(payload, dict) else ""
    try:
        if not isinstance(payload, dict):
            raise ValidationError("HTTP payload must be an object")
        parsed = ValidateCommandRequest.model_validate(payload)
        command = container.command_adapter.parse_publish_command(parsed.model_dump(exclude_none=True))
        result = container.command_service.validate_command(command)
        return JSONResponse(
            status_code=200,
            content=ValidateCommandResponse.model_validate(result).to_payload(),
        )
    except PydanticValidationError as exc:
        return JSONResponse(
            status_code=422,
            content=ValidateCommandInvalidResponse(
                request_id=request_id,
                error=ErrorInfo(code="validation_error", message=str(exc.errors()[0]["msg"])),
            ).to_payload(),
        )
    except (ValidationError, BridgeError) as exc:
        return JSONResponse(
            status_code=422,
            content=ValidateCommandInvalidResponse(
                request_id=request_id,
                error=ErrorInfo(code=exc.code, message=str(exc)),
            ).to_payload(),
        )
    except Exception as exc:
        LOGGER.exception("Failed to validate command")
        return JSONResponse(
            status_code=500,
            content=ValidateCommandInvalidResponse(
                status="error",
                request_id=request_id,
                error=ErrorInfo(code="validate_failed", message=str(exc)),
            ).to_payload(),
        )
