"""Web server assembly and entry point for the OLMON dashboard.

Telemetry collection, HTTP endpoints and the WebSocket stream are wired
together here. The heavy lifting lives in :mod:`olmon.web.service`,
:mod:`olmon.web.routes` and :mod:`olmon.web.websocket`.
"""
from __future__ import annotations

import asyncio
import logging
import os
import webbrowser

from fastapi import FastAPI, WebSocket

from olmon import __version__
from olmon.config import TelemetryConfig, WebConfig
from olmon.identity import OLMON_IDENTITY
from olmon.web.routes import build_router
from olmon.web.service import TelemetryService
from olmon.web.websocket import stream_endpoint


def create_app(telemetry: TelemetryConfig, web: WebConfig,
               identity=None, engine=None) -> FastAPI:
    """Build the FastAPI application with routes, stream and static assets.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.
        identity: Optional display identity; defaults to OlMon.
        engine: Optional pre-built telemetry engine; the service builds the
            Ollama engine when absent.

    Returns:
        A configured FastAPI application.
    """
    from fastapi.staticfiles import StaticFiles

    if identity is None:
        identity = OLMON_IDENTITY
    app = FastAPI(title=identity.name, version=__version__)
    service = TelemetryService(telemetry, web, engine=engine)
    app.state.service = service

    @app.on_event('startup')
    def _startup() -> None:
        service.start()

    @app.on_event('shutdown')
    def _shutdown() -> None:
        service.stop()

    app.include_router(build_router(service, identity))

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



def _dashboard_url(web: WebConfig) -> str:
    host = web.bind.strip('[]')
    host = {'0.0.0.0': '127.0.0.1', '::': '::1'}.get(host, host)
    if ':' in host:
        host = '[' + host + ']'
    return f'http://{host}:{web.port}/'


def _open_dashboard(url: str) -> None:
    try:
        opened = webbrowser.open(url, new=2)
    except (webbrowser.Error, OSError):
        opened = False
    if not opened:
        logging.getLogger('uvicorn.error').warning(
            'Could not open a browser. Open the dashboard manually: %s', url)


def serve(telemetry: TelemetryConfig, web: WebConfig,
          identity=None, engine=None) -> int:
    """Run the monitor web dashboard until interrupted.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.
        identity: Optional display identity; defaults to OlMon.
        engine: Optional pre-built telemetry engine.

    Returns:
        The process exit status.
    """
    import uvicorn

    app = create_app(telemetry, web, identity, engine)
    if not web.open_browser:
        uvicorn.run(app, host=web.bind, port=web.port, log_level='info')
        return 0

    class BrowserServer(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            """Open the browser once normal server startup has bound its sockets.

            Args:
                sockets: Optional sockets supplied by Uvicorn.
            """
            await super().startup(sockets=sockets)
            if self.started and not self.should_exit:
                url = _dashboard_url(web)
                await asyncio.get_running_loop().run_in_executor(
                    None, _open_dashboard, url)

    server = BrowserServer(uvicorn.Config(
        app, host=web.bind, port=web.port, log_level='info'))
    server.run()
    return 0
