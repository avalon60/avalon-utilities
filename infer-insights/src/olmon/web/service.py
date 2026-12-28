"""Independent telemetry service shared by the OLMON web endpoints.

Telemetry collection runs in a dedicated thread so that connecting or
disconnecting browser clients never restarts collection, resets statistics or
starts extra journal followers. Each client receives a bounded, dropped-on-
overflow queue of broadcast messages, so slow or disconnected clients cannot
block collection or accumulate unbounded backlogs.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Any, Optional

from olmon.config import TelemetryConfig, WebConfig
from olmon.core.models import Snapshot
from olmon.core.telemetry import TelemetryEngine

_CLIENT_QUEUE_MAX = 256


class TelemetryService:
    """Run telemetry collection and broadcast snapshots to web clients.

    The service owns a single engine and a background collection thread. It is
    the sole mutator of the engine, which keeps shared state access safe.
    """

    def __init__(self, telemetry: TelemetryConfig, web: WebConfig,
                 engine=None) -> None:
        """Create a service with its engine and client registry.

        Args:
            telemetry: The shared telemetry configuration.
            web: The web configuration (retention, interval source).
            engine: Optional pre-built telemetry engine; defaults to the
                Ollama engine for ``telemetry.base``.
        """
        self.engine = engine if engine is not None else TelemetryEngine(
            telemetry.base, telemetry.interval, stale_after=telemetry.stale_after,
            locf=telemetry.locf, show_legend=telemetry.show_legend,
            retention_seconds=web.retention_seconds)
        self._latest: Optional[Snapshot] = None
        self._clients: dict[int, queue.Queue] = {}
        self._clients_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._iteration = 0

    @property
    def latest(self) -> Optional[Snapshot]:
        """The most recent snapshot, if any."""
        return self._latest

    def start(self) -> None:
        """Begin the background telemetry collection loop."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop collection and release the engine's external handles."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self.engine.close()

    def register(self, client: int) -> queue.Queue:
        """Register a client queue and return it.

        Args:
            client: A unique client identifier.

        Returns:
            The bounded queue that will receive this client's broadcasts.
        """
        q: queue.Queue = queue.Queue(maxsize=_CLIENT_QUEUE_MAX)
        with self._clients_lock:
            self._clients[client] = q
        return q

    def unregister(self, client: int) -> None:
        """Remove a client and its queue.

        Args:
            client: The client identifier to remove.
        """
        with self._clients_lock:
            self._clients.pop(client, None)

    def snapshot_dict(self) -> dict[str, Any]:
        """Return the latest snapshot as a JSON-compatible mapping.

        Returns:
            The latest snapshot dictionary, or an empty object.
        """
        with self.engine._lock:
            return self._latest.to_dict() if self._latest else {}

    def history_dicts(self, limit: Optional[int] = None) -> list[dict[str, Any]]:
        """Return retained history samples as JSON-compatible mappings.

        Args:
            limit: Optional maximum number of most-recent samples.

        Returns:
            History sample mappings, oldest first.
        """
        with self.engine._lock:
            items = self.engine.history.items()
            if limit is not None and limit < len(items):
                items = items[-limit:]
            return [Snapshot._sample_dict(s) for s in items]

    def init_message(self) -> dict[str, Any]:
        """Build the initial state message for a newly connected client.

        Returns:
            A message containing the current snapshot and retained history.
        """
        with self.engine._lock:
            snapshot = self._latest.to_dict() if self._latest else {}
            history = [Snapshot._sample_dict(s) for s in self.engine.history.items()]
        return {'type': 'init', 'snapshot': snapshot, 'history': history}

    def _run(self) -> None:
        """Collection loop body, executed in a background thread."""
        interval = self.engine.interval
        while not self._stop.is_set():
            started = time.monotonic()
            self._iteration += 1
            with self.engine._lock:
                snapshot = self.engine.snapshot(self._iteration)
                self._latest = snapshot
                appended = (Snapshot._sample_dict(self.engine._cycle_appended)
                            if self.engine._cycle_appended else None)
                corrections = [Snapshot._sample_dict(s) for s in self.engine._cycle_corrections]
                self.engine._cycle_corrections = []
                snapshot_payload = snapshot.to_dict()
            self._broadcast({'type': 'tick', 'snapshot': snapshot_payload,
                             'appended': appended, 'corrections': corrections})
            elapsed = time.monotonic() - started
            self._stop.wait(max(0., interval - elapsed))

    def _broadcast(self, message: dict[str, Any]) -> None:
        """Push a message to every client queue, dropping for full queues.

        Args:
            message: The broadcast payload.
        """
        with self._clients_lock:
            clients = list(self._clients.values())
        for q in clients:
            try:
                q.put_nowait(message)
            except queue.Full:
                pass
