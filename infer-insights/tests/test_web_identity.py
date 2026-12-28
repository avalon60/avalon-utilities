"""Tests for identity injection and engine injection in the web layer.

The identity endpoint and the optional engine seam are the contract that
lets GufoMon share OlMon's web presentation without branching on engine
type. No live service and no background collection is used.
"""
from __future__ import annotations

import threading

import pytest

pytest.importorskip('fastapi')
from fastapi.testclient import TestClient  # noqa: E402

import olmon.web.server as web_server  # noqa: E402
import olmon.web.service as web_service  # noqa: E402
from olmon.config import TelemetryConfig, WebConfig  # noqa: E402
from olmon.core.history import HistoryBuffer  # noqa: E402
from olmon.core.models import (  # noqa: E402
    HostInfo, ResourceReading, Snapshot, ThroughputSample)
from olmon.identity import GUFOMON_IDENTITY, OLMON_IDENTITY  # noqa: E402

BASE = 'http://127.0.0.1:8080'


class StubEngine:
    """A minimal engine implementing the interface the service requires."""

    def __init__(self):
        self._lock = threading.RLock()
        self.interval = 5.0
        self.history = HistoryBuffer(60, None)
        self._cycle_appended = None
        self._cycle_corrections = []
        self.closed = False
        self.sample_calls = 0

    def snapshot(self, sample_number, hostname=''):
        self.sample_calls += 1
        host = HostInfo('h', '00:00:00', BASE, 'Unknown', True, 'Idle',
                        'blue', self.interval, sample_number, 'polling')
        return Snapshot(host=host, history=self.history.items())

    def close(self):
        self.closed = True


class StubService:
    """A stand-in exposing one serialisable snapshot with statistics."""

    def __init__(self, *args, **kwargs):
        stats = [ResourceReading('Requests in flight', 2.0,
                                 'llamacpp:requests_processing', 'count')]
        host = HostInfo('h', '00:00:00', BASE, 'Unknown', True, 'Idle',
                        'blue', 5.0, 1, 'polling')
        self._snapshot = Snapshot(
            host=host, stats=stats,
            history=[ThroughputSample(1.0, None, 'unknown', None, 'unknown',
                                      None, 'unknown', 1000)])

    def start(self):
        pass

    def stop(self):
        pass

    def snapshot_dict(self):
        return self._snapshot.to_dict()

    def history_dicts(self, limit=None):
        items = self._snapshot.history
        if limit is not None and limit < len(items):
            items = items[-limit:]
        return [Snapshot._sample_dict(s) for s in items]


@pytest.fixture
def app_client(monkeypatch):
    """A TestClient around the real create_app with a stub service."""
    monkeypatch.setattr(web_server, 'TelemetryService', StubService)
    telemetry = TelemetryConfig(base=BASE, interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)

    def make(identity=None):
        return TestClient(web_server.create_app(telemetry, web, identity))

    return make


def test_identity_endpoint_defaults_to_olmon(app_client):
    with app_client() as client:
        body = client.get('/api/v1/identity').json()
    assert body['name'] == 'OlMon'
    assert body['export_prefix'] == 'olmon-history'
    assert body['gen_basis'] == 'runner rolling rate'
    # OlMon has no advertised/runtime distinction to label.
    assert body['context_runtime_label'] == ''
    assert body['context_used_basis'] == ''


def test_identity_endpoint_returns_gufomon(app_client):
    with app_client(identity=GUFOMON_IDENTITY) as client:
        body = client.get('/api/v1/identity').json()
    assert body['name'] == 'GufoMon'
    assert body['export_prefix'] == 'gufomon-history'
    assert body['gen_basis'] == 'counter-derived rate'
    assert 'legendGen' in body['legend_notes']
    # GufoMon labels the runtime capacity and states the utilisation basis.
    assert body['context_runtime_label'] == 'runtime'
    assert 'advertised' in body['context_basis']
    assert 'runtime capacity' in body['context_basis']
    assert 'runtime capacity' in body['context_used_basis']
    assert 'harness' in body['context_basis']


def test_app_title_follows_identity(monkeypatch):
    monkeypatch.setattr(web_server, 'TelemetryService', StubService)
    telemetry = TelemetryConfig(base=BASE, interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    app = web_server.create_app(telemetry, web, GUFOMON_IDENTITY)
    assert app.title == 'GufoMon'


def test_telemetry_endpoint_serialises_stats(app_client):
    with app_client(identity=GUFOMON_IDENTITY) as client:
        body = client.get('/api/v1/telemetry').json()
    assert body['stats'] == [{'label': 'Requests in flight', 'value': 2.0,
                              'detail': 'llamacpp:requests_processing',
                              'kind': 'count'}]


def test_create_app_passes_engine_to_service(monkeypatch):
    captured = {}

    class CapturingService:
        def __init__(self, telemetry, web, engine=None):
            captured['engine'] = engine

        def start(self):
            pass

        def stop(self):
            pass

    monkeypatch.setattr(web_server, 'TelemetryService', CapturingService)
    engine = StubEngine()
    telemetry = TelemetryConfig(base=BASE, interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    web_server.create_app(telemetry, web, GUFOMON_IDENTITY, engine=engine)
    assert captured['engine'] is engine


def test_service_uses_injected_engine():
    engine = StubEngine()
    telemetry = TelemetryConfig(base=BASE, interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    service = web_service.TelemetryService(telemetry, web, engine=engine)
    assert service.engine is engine
    engine.history.append(ThroughputSample(
        1.0, 1.0, 'observed', None, 'unknown', None, 'unknown', 1000))
    message = service.init_message()
    assert len(message['history']) == 1
    assert service.history_dicts(limit=1) == message['history']
    service.stop()
    assert engine.closed is True


def test_service_defaults_to_constructing_the_ollama_engine(monkeypatch):
    captured = {}

    class FakeEngine:
        def __init__(self, base, interval, **kwargs):
            captured.update(base=base, interval=interval, kwargs=kwargs)

    monkeypatch.setattr(web_service, 'TelemetryEngine', FakeEngine)
    telemetry = TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    service = web_service.TelemetryService(telemetry, web)
    assert isinstance(service.engine, FakeEngine)
    assert captured['base'] == 'http://127.0.0.1:11434'
    assert captured['interval'] == 5.0
    assert captured['kwargs']['retention_seconds'] == 3600.0


def test_identity_dictionaries_are_json_compatible():
    for identity in (OLMON_IDENTITY, GUFOMON_IDENTITY):
        body = identity.to_dict()
        assert body['name'] == identity.name
        assert isinstance(body['legend_notes'], dict)