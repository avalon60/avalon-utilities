"""Versioned HTTP endpoints for OLMON monitoring data.

These endpoints expose the shared telemetry core to HTTP clients. All values
are read-only; no endpoint can mutate Ollama or its configuration.
"""
from __future__ import annotations

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from olmon.web.service import TelemetryService


def build_router(service: TelemetryService) -> APIRouter:
    """Build the ``/api/v1`` router bound to a telemetry service.

    Args:
        service: The telemetry service providing snapshots and history.

    Returns:
        A configured API router.
    """
    router = APIRouter(prefix='/api/v1')

    @router.get('/status')
    def status() -> JSONResponse:
        """Return host and service reachability information."""
        return JSONResponse(service.snapshot_dict().get('host', {}))

    @router.get('/models')
    def models() -> JSONResponse:
        """Return loaded model information and context estimates."""
        return JSONResponse(service.snapshot_dict().get('models', []))

    @router.get('/telemetry')
    def telemetry() -> JSONResponse:
        """Return the latest fully interpreted snapshot."""
        return JSONResponse(service.snapshot_dict())

    @router.get('/history')
    def history(limit: int = Query(default=60, ge=1, le=100000)) -> JSONResponse:
        """Return recent history samples.

        Args:
            limit: Maximum number of most-recent samples to return.
        """
        return JSONResponse({'samples': service.history_dicts(limit=limit)})

    return router
