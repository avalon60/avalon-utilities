"""Shared pytest configuration and fixtures for OLMON.

The fixtures here let the whole suite run without a live Ollama service, a
GPU or journal access. The telemetry core is exercised against stubbed API,
journal and resource sources.
"""
from __future__ import annotations

import os
import sys

# Make the ``olmon`` package importable even when it has not been installed,
# and always resolve to the real package (not the ``olmon.py`` launcher that
# sits alongside the ``src`` tree).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_REPO_ROOT, 'src')
# Force the source package ahead of the repo root (which holds the ``olmon.py``
# launcher of the same name). The editable install may already list ``src`` on
# the path, so simply re-ordering it to the front is what guarantees the real
# package wins over the launcher when tests are run from the repo root.
while _SRC in sys.path:
    sys.path.remove(_SRC)
sys.path.insert(0, _SRC)

import pytest  # noqa: E402

from olmon.config import TelemetryConfig, WebConfig  # noqa: E402


class StubJournal:
    """A stand-in for :class:`olmon.core.journal.Journal` in tests."""

    def __init__(self, status: str = 'following', records=None) -> None:
        self.status = status
        self._records = list(records or [])
        self.closed = False

    def drain(self):
        records, self._records = self._records, []
        return records

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def offline_engine(monkeypatch):
    """A telemetry engine with no reachable Ollama and no external I/O.

    The API, journal and resource sources are stubbed so the engine is fully
    deterministic and needs no live service.
    """
    import olmon.core.telemetry as telemetry
    import olmon.core.models as models

    monkeypatch.setattr(telemetry, 'Journal', lambda: StubJournal('following'))
    monkeypatch.setattr(telemetry, 'get_models', lambda base: ([], False))
    monkeypatch.setattr(telemetry, 'get_version', lambda base, available=True: 'Unknown')

    class StubResources:
        def read_all(self):
            return ([models.ResourceReading('CPU', 12.5, '', 'cpu')], False)

    monkeypatch.setattr(telemetry, 'ResourceCollector', StubResources)
    return telemetry.TelemetryEngine


@pytest.fixture
def online_engine(monkeypatch):
    """A telemetry engine reporting one loaded model, fully stubbed."""
    import olmon.core.telemetry as telemetry
    import olmon.core.models as models

    model = {'name': 'llama3:8b', 'size': 4000000000, 'size_vram': 4000000000,
             'context_length': 8192, 'details': {'quantization_level': 'Q4_K_M'},
             'expires_at': '2099-01-01T00:00:00Z'}
    monkeypatch.setattr(telemetry, 'Journal', lambda: StubJournal('following'))
    monkeypatch.setattr(telemetry, 'get_models', lambda base: ([model], True))
    monkeypatch.setattr(telemetry, 'get_version', lambda base, available=True: '0.34.2')

    class StubResources:
        def read_all(self):
            return ([models.ResourceReading('CPU', 12.5, '', 'cpu')], False)

    monkeypatch.setattr(telemetry, 'ResourceCollector', StubResources)
    return telemetry.TelemetryEngine


@pytest.fixture
def telemetry_config() -> TelemetryConfig:
    """A valid terminal/telemetry configuration."""
    return TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0)


@pytest.fixture
def web_config() -> WebConfig:
    """A valid web configuration."""
    return WebConfig(enabled=True, bind='127.0.0.1', port=8765, retention_seconds=3600.0)
