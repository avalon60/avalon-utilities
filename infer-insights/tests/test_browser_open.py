"""Verify optional browser opening after web server readiness."""
# Author: Clive Bostock
# Date: 22-Dec-2026
# Description: Cover browser opt-in, URL mapping and startup failure behaviour.
# Purpose: Keep default invocations free of browser side effects.
# Usage: python -m pytest tests/test_browser_open.py
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.

import asyncio
import json
from unittest.mock import Mock

import pytest

from olmon import cli
from olmon.config import TelemetryConfig, WebConfig
from olmon.web import server

TELEMETRY = TelemetryConfig("http://localhost:11434", 5)


def test_browser_flag_requires_web_and_defaults_off():
    """The optional flag is accepted only with explicit web mode."""
    parser = cli.build_parser()
    _, defaults = cli._parse(parser.parse_args([]))
    assert not defaults.enabled and not defaults.open_browser
    _, web = cli._parse(parser.parse_args(["--web", "--open-browser"]))
    assert web.enabled and web.open_browser
    with pytest.raises(SystemExit) as error:
        cli.main(["--open-browser"])
    assert error.value.code == 2


@pytest.mark.parametrize("bind, expected", [
    ("0.0.0.0", "127.0.0.1"), ("::", "[::1]"), ("[::]", "[::1]"),
    ("127.0.0.1", "127.0.0.1"), ("::1", "[::1]"),
    ("monitor.example", "monitor.example")])
def test_browser_url_maps_wildcards_and_brackets_ipv6(bind, expected):
    """Browser addresses are usable locally instead of wildcard bind hosts."""
    assert server._dashboard_url(WebConfig(bind=bind, port=4321)) == f"http://{expected}:4321/"


@pytest.mark.parametrize("ready", [True, False])
def test_browser_opens_only_after_ready(monkeypatch, ready):
    """No probe or browser runs until the sole server has completed startup."""
    import uvicorn

    events = []
    class InlineExecutor:
        async def run_in_executor(self, executor, function, *args):
            return function(*args)

    monkeypatch.setattr(server.asyncio, "get_running_loop", lambda: InlineExecutor())
    monkeypatch.setattr(server, "create_app", lambda *_: object())
    monkeypatch.setattr(server.webbrowser, "open", lambda url, new: events.append(("browser", url)) or True)

    class FakeServer:
        def __init__(self, config):
            self.started = False
            self.should_exit = not ready

        async def startup(self, sockets=None):
            events.append(("startup", sockets))
            self.started = ready

        def run(self):
            asyncio.run(self.startup())

    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    assert server.serve(TELEMETRY, WebConfig(enabled=True, open_browser=True)) == 0
    assert events[0][0] == "startup"
    assert [event[0] for event in events] == (["startup", "browser"] if ready else ["startup"])


def test_default_web_uses_existing_server_without_browser(monkeypatch):
    """Ordinary --web retains the existing server run entry point."""
    import uvicorn

    calls = []
    monkeypatch.setattr(server, "create_app", lambda *_: object())
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: calls.append(kw))
    monkeypatch.setattr(server.webbrowser, "open", lambda *_a, **_kw: pytest.fail("unexpected browser"))
    server.serve(TELEMETRY, WebConfig(enabled=True))
    assert calls == [{"host": "127.0.0.1", "port": 8765, "log_level": "info"}]


def test_browser_failure_leaves_server_usable(monkeypatch):
    """Missing browser handlers report a manual URL without aborting serving."""
    monkeypatch.setattr(server.webbrowser, "open", lambda *_a, **_kw: False)
    logger = server.logging.getLogger('uvicorn.error')
    warning = Mock()
    monkeypatch.setattr(logger, 'warning', warning)
    server._open_dashboard("http://127.0.0.1:8765/")
    warning.assert_called_once_with(
        'Could not open a browser. Open the dashboard manually: %s',
        'http://127.0.0.1:8765/')


@pytest.mark.parametrize('identity, endpoint, expected', [
    ('GufoMon', 'http://zen:8080', 0),
    ('GufoMon', 'http://atlas:8080', 1),
    ('OlMon', 'http://zen:8080', 1),
])
def test_reuse_requires_matching_monitor_and_target(monkeypatch, identity, endpoint, expected):
    """Only the requested GufoMon target can reuse an occupied port."""
    payloads = iter([{'name': identity}, {'endpoint': endpoint}])
    opened = []
    class Response:
        status = 200
        def read(self, _limit):
            return json.dumps(next(payloads)).encode()
    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, *_args, **_kwargs):
            pass
        def getresponse(self):
            return Response()
        def close(self):
            pass
    monkeypatch.setattr(server.http.client, 'HTTPConnection', Connection)
    monkeypatch.setattr(server, '_open_dashboard', opened.append)
    monkeypatch.setattr(server, '_port_conflict', lambda *_args: 1)
    config = TelemetryConfig('http://zen:8080', 5)
    assert server._reuse_gufo(config, WebConfig(bind='0.0.0.0', port=8766)) == expected
    assert opened == (['http://127.0.0.1:8766/'] if expected == 0 else [])


def test_reuse_starts_when_no_listener_exists(monkeypatch):
    """A refused connection lets the launcher start a fresh monitor."""
    class Connection:
        def __init__(self, *_args, **_kwargs):
            pass
        def request(self, *_args, **_kwargs):
            raise ConnectionRefusedError()
        def close(self):
            pass
    monkeypatch.setattr(server.http.client, 'HTTPConnection', Connection)
    assert server._reuse_gufo(TELEMETRY, WebConfig()) is None
