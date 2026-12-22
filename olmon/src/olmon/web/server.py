"""Web server assembly and entry point for the OLMON dashboard.

Telemetry collection, HTTP endpoints and the WebSocket stream are wired
together here. The heavy lifting lives in :mod:`olmon.web.service`,
:mod:`olmon.web.routes` and :mod:`olmon.web.websocket`.
"""
from __future__ import annotations

import os

from fastapi import FastAPI, WebSocket

from olmon.config import TelemetryConfig, WebConfig
from olmon.web.routes import build_router
from olmon.web.service import TelemetryService
from olmon.web.websocket import stream_endpoint


def create_app(telemetry: TelemetryConfig, web: WebConfig) -> FastAPI:
    """Build the FastAPI application with routes, stream and static assets.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.

    Returns:
        A configured FastAPI application.
    """
    from fastapi.staticfiles import StaticFiles

    app = FastAPI(title='OLMON', version='0.2.0')
    service = TelemetryService(telemetry, web)
    app.state.service = service

    @app.on_event('startup')
    def _startup() -> None:
        service.start()

    @app.on_event('shutdown')
    def _shutdown() -> None:
        service.stop()

    app.include_router(build_router(service))

    async def stream(websocket: WebSocket) -> None:
        """WebSocket route delegating to the shared stream handler.

        Args:
            websocket: The accepted WebSocket connection (injected by FastAPI).
        """
        await stream_endpoint(websocket, service)

    app.add_api_websocket_route('/api/v1/stream', stream)
    static_dir = os.path.join(os.path.dirname(__file__), 'static')
    app.mount('/', StaticFiles(directory=static_dir, html=True), name='static')
    return app


def serve(telemetry: TelemetryConfig, web: WebConfig) -> int:
    """Run the OLMON web dashboard until interrupted.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.

    Returns:
        The process exit status.
    """
    import uvicorn

    app = create_app(telemetry, web)
    uvicorn.run(app, host=web.bind, port=web.port, log_level='info')
    return 0
