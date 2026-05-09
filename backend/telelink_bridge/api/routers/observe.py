from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError as PydanticValidationError

from ...bootstrap.container import get_container
from ...shared.exceptions import BridgeError, ValidationError
from ..errors import json_error_response
from ..schemas.observe import (
    DeleteRecordingResponse,
    ExportDetailResponse,
    ObserveSchemaResponse,
    ObserveStatusResponse,
    ObserveTopicsResponse,
    RecordingExportRequest,
    RecordingFieldsResponse,
    RecordingMetadata,
    RecordingQueryRequest,
    RecordingsResponse,
    StartRecordingRequest,
    ObserveSeriesResponse,
)

router = APIRouter()


@router.get("/api/observe/status")
async def observe_status(request: Request) -> dict[str, Any]:
    payload = get_container(request.app).observe_service.get_status()
    return ObserveStatusResponse.model_validate(payload).to_payload(exclude_none=False)


@router.get("/api/observe/topics")
async def observe_topics(request: Request) -> dict[str, Any]:
    container = get_container(request.app)
    return ObserveTopicsResponse(
        topics=container.observe_service.topic_catalog.get_topics()
    ).to_payload(exclude_none=False)


@router.get("/api/observe/schema")
async def observe_schema(request: Request, topic: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        return JSONResponse(
            status_code=200,
            content=ObserveSchemaResponse.model_validate(
                container.observe_service.topic_catalog.get_schema(topic)
            ).to_payload(exclude_none=False),
        )
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.post("/api/observe/recordings")
async def observe_start_recording(request: Request, payload: Any = Body(...)) -> JSONResponse:
    container = get_container(request.app)
    try:
        if not isinstance(payload, dict):
            raise ValidationError("HTTP payload must be an object")
        parsed = StartRecordingRequest.model_validate(payload)
        recording = container.observe_service.recordings.start_recording(
            name=parsed.name,
            topics=parsed.topics,
            notes=parsed.notes,
        )
        return JSONResponse(
            status_code=201,
            content=RecordingMetadata.model_validate(recording).to_payload(),
        )
    except PydanticValidationError as exc:
        return json_error_response(ValidationError(str(exc.errors()[0]["msg"])), status_code=422)
    except BridgeError as exc:
        status_code = 409 if exc.code == "recording_conflict" else 422
        return json_error_response(exc, status_code=status_code)


@router.post("/api/observe/recordings/{recording_id}/stop")
async def observe_stop_recording(request: Request, recording_id: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        return JSONResponse(
            status_code=200,
            content=RecordingMetadata.model_validate(
                container.observe_service.recordings.stop_recording()
            ).to_payload(),
        )
    except BridgeError as exc:
        status_code = 409 if exc.code == "recording_conflict" else 422
        return json_error_response(exc, status_code=status_code)


@router.get("/api/observe/recordings")
async def observe_recordings(request: Request) -> dict[str, Any]:
    container = get_container(request.app)
    return RecordingsResponse(
        recordings=container.observe_service.recording_queries.list_recordings()
    ).to_payload()


@router.get("/api/observe/recordings/{recording_id}")
async def observe_recording_detail(request: Request, recording_id: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        return JSONResponse(
            status_code=200,
            content=RecordingMetadata.model_validate(
                container.observe_service.recording_queries.get_recording(recording_id)
            ).to_payload(),
        )
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.get("/api/observe/recordings/{recording_id}/fields")
async def observe_recording_fields(request: Request, recording_id: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        return JSONResponse(
            status_code=200,
            content=RecordingFieldsResponse(
                fields=container.observe_service.recording_queries.get_recording_fields(recording_id)
            ).to_payload(),
        )
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.post("/api/observe/recordings/{recording_id}/query")
async def observe_recording_query(request: Request, recording_id: str, payload: Any = Body(...)) -> JSONResponse:
    container = get_container(request.app)
    try:
        if not isinstance(payload, dict):
            raise ValidationError("HTTP payload must be an object")
        parsed = RecordingQueryRequest.model_validate(payload)
        max_points = (
            parsed.max_points_per_series
            if parsed.max_points_per_series is not None
            else container.config.observe.max_points_per_series_response
        )
        query = container.observe_service.recording_queries.query_recording(
            recording_id=recording_id,
            selectors=[selector.to_payload() for selector in parsed.selectors],
            start_ms=parsed.start_ms,
            end_ms=parsed.end_ms,
            max_points_per_series=max_points,
        )
        return JSONResponse(
            status_code=200,
            content=ObserveSeriesResponse.model_validate(query).to_payload(),
        )
    except PydanticValidationError as exc:
        return json_error_response(ValidationError(str(exc.errors()[0]["msg"])), status_code=422)
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.post("/api/observe/recordings/{recording_id}/exports/csv")
async def observe_recording_export(request: Request, recording_id: str, payload: Any = Body(...)) -> JSONResponse:
    container = get_container(request.app)
    try:
        if not isinstance(payload, dict):
            raise ValidationError("HTTP payload must be an object")
        parsed = RecordingExportRequest.model_validate(payload)
        export = container.observe_service.recording_queries.create_csv_export(
            recording_id=recording_id,
            selectors=[selector.to_payload() for selector in parsed.selectors],
            start_ms=parsed.start_ms,
            end_ms=parsed.end_ms,
        )
        return JSONResponse(
            status_code=201,
            content=ExportDetailResponse.model_validate(export).to_payload(),
        )
    except PydanticValidationError as exc:
        return json_error_response(ValidationError(str(exc.errors()[0]["msg"])), status_code=422)
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.get("/api/observe/exports/{export_id}")
async def observe_export_detail(request: Request, export_id: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        return JSONResponse(
            status_code=200,
            content=ExportDetailResponse.model_validate(
                container.observe_service.recording_queries.get_export(export_id)
            ).to_payload(exclude_none=False),
        )
    except BridgeError as exc:
        return json_error_response(exc, status_code=422)


@router.get("/api/observe/exports/{export_id}/download")
async def observe_export_download(request: Request, export_id: str) -> FileResponse:
    container = get_container(request.app)
    path = container.observe_service.recording_queries.get_export_download_path(export_id)
    return FileResponse(path)


@router.get("/api/observe/recordings/{recording_id}/download/mcap")
async def observe_recording_download(request: Request, recording_id: str) -> FileResponse:
    container = get_container(request.app)
    path = container.observe_service.recording_queries.get_recording_download_path(recording_id)
    return FileResponse(path)


@router.delete("/api/observe/recordings/{recording_id}")
async def observe_recording_delete(request: Request, recording_id: str) -> JSONResponse:
    container = get_container(request.app)
    try:
        container.observe_service.recording_queries.delete_recording(recording_id)
        return JSONResponse(
            status_code=200,
            content=DeleteRecordingResponse(recording_id=recording_id).to_payload(),
        )
    except BridgeError as exc:
        status_code = 409 if exc.code == "recording_conflict" else 422
        return json_error_response(exc, status_code=status_code)
