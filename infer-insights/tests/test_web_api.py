"""Tests for the web HTTP API, static assets and WebSocket stream.

Uses a mock telemetry service (no live Ollama, no background collection
thread) and FastAPI's TestClient. Requires the ``web`` extras to be
installed (fastapi + httpx).
"""
from __future__ import annotations

import queue

import pytest

pytest.importorskip('fastapi')
from fastapi.testclient import TestClient  # noqa: E402

import olmon.web.server as web_server  # noqa: E402
from olmon.config import TelemetryConfig, WebConfig  # noqa: E402
from olmon.core.models import HostInfo, Snapshot, ThroughputSample  # noqa: E402


class MockService:
    """A minimal stand-in implementing the service interface the app uses."""

    def __init__(self, *args, **kwargs):
        self._clients = {}
        host = HostInfo('h', '00:00:00', 'http://127.0.0.1', '0.34.2',
                        True, 'Generating', 'green', 5.0, 3, 'following')
        samples = [ThroughputSample(float(i), 1.0, 'observed', None, 'unknown',
                                    10.0, 'observed', i * 1000) for i in range(1, 6)]
        self._snapshot = Snapshot(host=host, history=samples)

    # Lifecycle hooks used by create_app's startup/shutdown handlers.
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

    def init_message(self):
        return {'type': 'init', 'snapshot': self.snapshot_dict(),
                'history': self.history_dicts()}

    def register(self, client):
        q = queue.Queue(maxsize=256)
        self._clients[client] = q
        return q

    def unregister(self, client):
        self._clients.pop(client, None)


@pytest.fixture
def client(monkeypatch):
    # Exercise the real create_app() wiring (router, websocket route, static
    # assets) but substitute a mock service so no live Ollama service is used.
    monkeypatch.setattr(web_server, 'TelemetryService', MockService)
    telemetry = TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0)
    web = WebConfig(enabled=True, retention_seconds=3600.0)
    app = web_server.create_app(telemetry, web)
    with TestClient(app) as test_client:
        yield test_client


def test_status_endpoint(client):
    resp = client.get('/api/v1/status')
    assert resp.status_code == 200
    body = resp.json()
    assert body['hostname'] == 'h'
    assert body['online'] is True


def test_models_endpoint(client):
    resp = client.get('/api/v1/models')
    assert resp.status_code == 200
    assert resp.json() == []


def test_telemetry_endpoint(client):
    resp = client.get('/api/v1/telemetry')
    assert resp.status_code == 200
    body = resp.json()
    assert body['host']['hostname'] == 'h'
    assert len(body['history']) == 5


def test_history_endpoint_limit(client):
    resp = client.get('/api/v1/history', params={'limit': 3})
    assert resp.status_code == 200
    assert len(resp.json()['samples']) == 3


def test_history_endpoint_rejects_bad_limit(client):
    assert client.get('/api/v1/history', params={'limit': 0}).status_code == 422
    assert client.get('/api/v1/history', params={'limit': -5}).status_code == 422


def test_index_html_is_served(client):
    resp = client.get('/')
    assert resp.status_code == 200
    assert 'text/html' in resp.headers.get('content-type', '')


def test_static_assets_are_served(client):
    for path in ('/css/dashboard.css', '/js/dashboard.js', '/vendor/echarts.min.js'):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert len(resp.content) > 0


def test_websocket_sends_init_message(client):
    with client.websocket_connect('/api/v1/stream') as ws:
        message = ws.receive_json()
        assert message['type'] == 'init'
        assert message['snapshot']['host']['hostname'] == 'h'
        assert len(message['history']) == 5
