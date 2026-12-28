"""Tests for the read-only Ollama API wrapper.

Network access is avoided by stubbing the low-level ``api`` helper; the goal
is to verify availability handling and error containment.
"""
from __future__ import annotations

import pytest

import olmon.core.ollama_api as ollama_api
from olmon.core.ollama_api import OllamaError


def test_get_models_returns_list_and_available(monkeypatch):
    models = [{'name': 'llama3:8b'}]
    monkeypatch.setattr(ollama_api, 'api', lambda base, path: {'models': models})
    result, available = ollama_api.get_models('http://127.0.0.1:11434')
    assert result == models
    assert available is True


def test_get_models_contains_unreachable_service(monkeypatch):
    def raise_unreachable(base, path):
        raise OSError('connection refused')

    monkeypatch.setattr(ollama_api, 'api', raise_unreachable)
    result, available = ollama_api.get_models('http://127.0.0.1:11434')
    assert result == []
    assert available is False


def test_get_models_rejects_bad_payload(monkeypatch):
    monkeypatch.setattr(ollama_api, 'api', lambda base, path: {'models': 'nope'})
    result, available = ollama_api.get_models('http://127.0.0.1:11434')
    assert result == []
    assert available is False


def test_get_version_short_circuits_when_unavailable(monkeypatch):
    def never_called(base, path):
        raise AssertionError('api must not be called when unavailable')

    monkeypatch.setattr(ollama_api, 'api', never_called)
    assert ollama_api.get_version('http://127.0.0.1:11434', available=False) == 'Unknown'


def test_get_version_returns_reported_version(monkeypatch):
    monkeypatch.setattr(ollama_api, 'api', lambda base, path: {'version': '0.34.2'})
    assert ollama_api.get_version('http://127.0.0.1:11434', available=True) == '0.34.2'


def test_get_version_contains_errors(monkeypatch):
    def raise_error(base, path):
        raise OllamaError('bad')

    monkeypatch.setattr(ollama_api, 'api', raise_error)
    assert ollama_api.get_version('http://127.0.0.1:11434', available=True) == 'Unknown'
