"""Tests for the web telemetry service (client registry, broadcast, state).

The underlying engine is stubbed so these tests are deterministic and need no
live Ollama service.
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

import olmon.web.service as service
from olmon.core import telemetry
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


def test_tick_broadcasts_event_time_corrections(
        online_engine, monkeypatch, telemetry_config: TelemetryConfig, web_config: WebConfig) -> None:
    """Send late journal evidence to connected clients at its historical point."""
    now = 10.0
    monkeypatch.setattr(telemetry, 'time', SimpleNamespace(monotonic=lambda: now, time=lambda: now))
    svc = TelemetryService(telemetry_config, web_config)
    engine = svc.engine
    engine.snapshot(1)
    now = 15.0
    engine.snapshot(2)
    engine._cycle_corrections.clear()
    for stamp, message in [
        (11, 'new prompt, n_ctx_slot = 8192, task.n_tokens = 160'),
        (12, 'prompt processing progress n_tokens = 160 n_past = 120'),
        (13, 'n_gen = 100, tg = 20.5 t/s, tg_3s = 25.0'),
        (17, 'prompt eval time = 2000 ms / 160 tokens (12.5 ms per token, 80.0 tokens per second)'),
    ]:
        engine.journal._records.append({
            '_BOOT_ID': engine.boot_id, '_SYSTEMD_INVOCATION_ID': 'invocation',
            '_STREAM_ID': 'runner', '__MONOTONIC_TIMESTAMP': str(stamp * 1_000_000),
            'MESSAGE': f'id 1 | task 2 | {message}',
        })
    client = svc.register(1)
    original_broadcast = svc._broadcast

    def broadcast_once(message):
        original_broadcast(message)
        svc._stop.set()

    monkeypatch.setattr(svc, '_broadcast', broadcast_once)
    now = 20.0
    svc._run()

    tick = client.get_nowait()
    assert tick['type'] == 'tick'
    assert tick['appended'] == tick['snapshot']['history'][-1]
    corrected = tick['snapshot']['history'][1]
    assert corrected in tick['corrections']
    assert corrected['generation'] == 25.0
    assert corrected['prefill'] == 80.0
    assert corrected['prefill_quality'] == Quality.RECONSTRUCTED
    # Decode confirms completion and rebases the planned 160-token prompt.
    assert corrected['context'] == 100.0 * 260 / 8192
    assert corrected['context_quality'] == Quality.CALCULATED
    assert corrected == svc.history_dicts()[1]


def test_start_runs_and_stop_cleans_up(svc):
    svc.start()
    assert svc._thread is not None
    deadline = time.monotonic() + 2.0
    while svc._latest is None and time.monotonic() < deadline:
        time.sleep(0.02)
    svc.stop()
    assert svc._thread is None
    assert svc.engine.closed is True
