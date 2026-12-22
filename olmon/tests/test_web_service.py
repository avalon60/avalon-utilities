"""Tests for the web telemetry service (client registry, broadcast, state).

The underlying engine is stubbed so these tests are deterministic and need no
live Ollama service.
"""
from __future__ import annotations

import threading
import time

import pytest

import olmon.web.service as service
from olmon.config import TelemetryConfig, WebConfig
from olmon.core.models import HostInfo, Quality, Snapshot, ThroughputSample
from olmon.web.service import TelemetryService


class FakeHistory:
    def __init__(self, samples):
        self._samples = samples

    def items(self):
        return list(self._samples)


class StubEngine:
    def __init__(self, *args, **kwargs):
        self._lock = threading.RLock()
        self.interval = 5.0
        self.history = FakeHistory([ThroughputSample(1.0, 1.0, 'observed',
                                                     None, 'unknown', 10.0,
                                                     'observed')])
        self._cycle_appended = None
        self._cycle_corrections = []
        self._snap = None
        self.closed = False

    def snapshot(self, n):
        host = HostInfo('h', '00:00:00', 'http://127.0.0.1', 'Unknown',
                        False, 'Ollama unavailable', 'red', 5.0, n, 'following')
        self._snap = Snapshot(host=host, history=self.history.items())
        return self._snap

    def close(self):
        self.closed = True


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setattr(service, 'TelemetryEngine', StubEngine)
    telemetry = TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    return TelemetryService(telemetry, web)


def test_register_returns_bounded_queue(svc):
    q = svc.register(1)
    assert q.maxsize == service._CLIENT_QUEUE_MAX
    assert svc._clients[1] is q


def test_unregister_removes_client(svc):
    svc.register(1)
    svc.unregister(1)
    assert 1 not in svc._clients
    svc.unregister(999)  # Removing an unknown client is safe.


def test_snapshot_dict_empty_then_populated(svc):
    assert svc.snapshot_dict() == {}
    with svc.engine._lock:
        svc.engine.snapshot(1)
        svc._latest = svc.engine._snap
    d = svc.snapshot_dict()
    assert d['host']['hostname'] == 'h'
    assert d['host']['online'] is False


def test_history_dicts_honours_limit(svc):
    # FakeHistory has one sample; the limit should never exceed what exists.
    out = svc.history_dicts(limit=10)
    assert len(out) == 1
    assert out[0]['generation'] == 1.0


def test_init_message_shape(svc):
    msg = svc.init_message()
    assert msg['type'] == 'init'
    assert 'snapshot' in msg and 'history' in msg


def test_broadcast_drops_for_full_queues_without_raising(svc):
    q = svc.register(1)
    # Fill the bounded queue to capacity.
    for _ in range(service._CLIENT_QUEUE_MAX):
        q.put_nowait({'x': 1})
    svc._broadcast({'type': 'tick', 'snapshot': {}})  # Must not raise.
    assert q.full()


def test_live_tick_broadcasts_new_observed_prefill(
        online_engine, telemetry_config: TelemetryConfig, web_config: WebConfig) -> None:
    """Send freshly collected prefill to clients already connected."""
    svc = TelemetryService(telemetry_config, web_config)
    svc.engine.prefill_pending.append(120.0)
    client = svc.register(1)

    svc.start()
    try:
        tick = client.get(timeout=2.0)
        assert tick['type'] == 'tick'
        assert tick['corrections'] == []
        assert tick['appended'] == tick['snapshot']['history'][-1]
        assert tick['appended']['prefill'] == 120.0
        assert tick['appended']['prefill_quality'] == Quality.OBSERVED
    finally:
        svc.stop()


def test_start_runs_and_stop_cleans_up(svc):
    svc.start()
    assert svc._thread is not None
    deadline = time.monotonic() + 2.0
    while svc._latest is None and time.monotonic() < deadline:
        time.sleep(0.02)
    svc.stop()
    assert svc._thread is None
    assert svc.engine.closed is True
