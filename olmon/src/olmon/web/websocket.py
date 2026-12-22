"""WebSocket telemetry stream for the OLMON dashboard.

The stream delivers the current state on connect and then incremental updates:
newly appended samples, retrospective corrections and the per-cycle snapshot.
Messages are drawn from a bounded per-client queue, so a slow client is simply
left behind rather than blocking collection.
"""
from __future__ import annotations

import asyncio
import queue
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from olmon.web.service import TelemetryService


async def stream_endpoint(websocket: WebSocket, service: TelemetryService) -> None:
    """Serve one connected dashboard client.

    Args:
        websocket: The accepted WebSocket connection.
        service: The telemetry service to broadcast from.
    """
    await websocket.accept()
    client_id = id(websocket)
    q = service.register(client_id)
    try:
        await websocket.send_json(service.init_message())
        loop = asyncio.get_running_loop()
        while True:
            try:
                message: dict[str, Any] = await loop.run_in_executor(
                    None, q.get, True, 1.0)
            except queue.Empty:
                continue
            await websocket.send_json(message)
    except WebSocketDisconnect:
        pass
    finally:
        service.unregister(client_id)
