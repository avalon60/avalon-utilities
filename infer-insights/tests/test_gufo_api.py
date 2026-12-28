"""Tests for the read-only Gufo HTTP API wrapper.

Network access is avoided by stubbing the low-level ``http_get`` helper;
the goal is to verify availability handling, error containment and the
read-only guarantee that only GET requests are ever issued.
"""
from __future__ import annotations

import json

import pytest

import olmon.core.gufo_api as gufo_api
from olmon.core.gufo_api import GufoError, served_model

BASE = 'http://127.0.0.1:8080'


def _stub(monkeypatch, responses):
    """Replace ``http_get`` with a responder mapping path to body or exception."""

    def responder(base, path, timeout=2.0):
        result = responses[path]
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(gufo_api, 'http_get', responder)


def test_get_health_reports_status(monkeypatch):
    _stub(monkeypatch, {'/health': json.dumps({'status': 'ok'})})
    assert gufo_api.get_health(BASE) == (True, 'ok')


def test_get_health_unreachable_is_contained(monkeypatch):
    _stub(monkeypatch, {'/health': OSError('connection refused')})
    assert gufo_api.get_health(BASE) == (False, '')


def test_get_health_tolerates_non_json_and_unexpected_shapes(monkeypatch):
    _stub(monkeypatch, {'/health': 'not json'})
    assert gufo_api.get_health(BASE) == (True, '')
    _stub(monkeypatch, {'/health': json.dumps(['a list'])})
    assert gufo_api.get_health(BASE) == (True, '')
    _stub(monkeypatch, {'/health': json.dumps({'other': 1})})
    assert gufo_api.get_health(BASE) == (True, '')


def test_get_models_returns_data_list(monkeypatch):
    models = [{'id': 'qwen', 'context_length': 1048576}]
    _stub(monkeypatch, {'/v1/models': json.dumps({'data': models})})
    result, available = gufo_api.get_models(BASE)
    assert result == models
    assert available is True


def test_get_models_filters_non_dict_entries(monkeypatch):
    body = json.dumps({'data': [{'id': 'qwen'}, 'junk', 42]})
    _stub(monkeypatch, {'/v1/models': body})
    result, available = gufo_api.get_models(BASE)
    assert result == [{'id': 'qwen'}]
    assert available is True


def test_get_models_contains_unreachable_and_bad_payloads(monkeypatch):
    _stub(monkeypatch, {'/v1/models': OSError('refused')})
    assert gufo_api.get_models(BASE) == ([], False)
    _stub(monkeypatch, {'/v1/models': 'not json'})
    assert gufo_api.get_models(BASE) == ([], False)
    _stub(monkeypatch, {'/v1/models': json.dumps({'data': 'nope'})})
    assert gufo_api.get_models(BASE) == ([], False)
    _stub(monkeypatch, {'/v1/models': json.dumps({'other': 1})})
    assert gufo_api.get_models(BASE) == ([], False)


def test_get_props_returns_dictionary(monkeypatch):
    props = {'model': 'qwen', 'total_slots': 1,
             'default_generation_settings': {'n_ctx': 200000}}
    _stub(monkeypatch, {'/props': json.dumps(props)})
    result, available = gufo_api.get_props(BASE)
    assert result == props
    assert available is True


def test_get_props_contains_unreachable_and_bad_payloads(monkeypatch):
    _stub(monkeypatch, {'/props': OSError('refused')})
    assert gufo_api.get_props(BASE) == (None, False)
    _stub(monkeypatch, {'/props': GufoError('bad utf-8')})
    assert gufo_api.get_props(BASE) == (None, False)
    _stub(monkeypatch, {'/props': 'not json'})
    assert gufo_api.get_props(BASE) == (None, False)
    _stub(monkeypatch, {'/props': json.dumps(['a list'])})
    assert gufo_api.get_props(BASE) == (None, False)


def test_get_metrics_parses_scrape(monkeypatch):
    body = 'llamacpp:tokens_predicted_total 7\ngufo_device_lost_total 0\n'
    _stub(monkeypatch, {'/metrics': body})
    families, available = gufo_api.get_metrics(BASE)
    assert available is True
    assert families['llamacpp:tokens_predicted_total'].scalar() == 7.0


def test_get_metrics_contains_unreachable(monkeypatch):
    _stub(monkeypatch, {'/metrics': OSError('refused')})
    assert gufo_api.get_metrics(BASE) == ({}, False)


def test_served_model_returns_first_entry():
    models = [{'id': 'qwen'}, {'id': 'other'}]
    assert served_model(models) == {'id': 'qwen'}
    assert served_model([]) is None


def test_http_get_issues_only_get_requests(monkeypatch):
    """The read-only guarantee: requests carry no body and use GET only."""
    calls = []

    class StubResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"status": "ok"}'

    class StubOpener:
        def open(self, url, timeout=None):
            calls.append((url, timeout))
            return StubResponse()

    monkeypatch.setattr(gufo_api.urllib.request, 'build_opener',
                        lambda *handlers: StubOpener())
    body = gufo_api.http_get(BASE, '/health', timeout=1.5)
    assert body == '{"status": "ok"}'
    assert calls == [(BASE + '/health', 1.5)]


def test_http_get_rejects_non_utf8(monkeypatch):
    class StubResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'\xff\xfe'

    class StubOpener:
        def open(self, url, timeout=None):
            return StubResponse()

    monkeypatch.setattr(gufo_api.urllib.request, 'build_opener',
                        lambda *handlers: StubOpener())
    with pytest.raises(GufoError):
        gufo_api.http_get(BASE, '/health')