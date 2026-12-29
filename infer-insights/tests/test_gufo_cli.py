"""Tests for the GufoMon command-line interface.

``gufomon`` is a single combined entry point: the terminal dashboard runs
by default and ``--web`` launches the browser dashboard, mirroring OlMon.
These tests cover the address resolution order (``--host``, ``GUFO_HOST``,
then the default), the documented defaults, validation and the entry-point
wiring that injects the GufoMon identity and engine into the shared
presentation layers. No network access or server startup occurs.
"""
from __future__ import annotations

import argparse

import pytest

import olmon.gufo_cli as gufo_cli
from olmon.core.gufo_telemetry import GufoTelemetryEngine
from olmon.identity import GUFOMON_IDENTITY


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Keep the ambient GUFO_HOST out of resolution tests."""
    monkeypatch.delenv('GUFO_HOST', raising=False)
    monkeypatch.delenv('INFER_INSIGHTS_REUSE_GUFOMON', raising=False)


def test_resolve_host_prefers_argument_then_environment_then_default():
    assert gufo_cli.resolve_host(None) == 'http://127.0.0.1:8080'


def test_resolve_host_uses_environment(monkeypatch):
    monkeypatch.setenv('GUFO_HOST', 'envhost:9000')
    assert gufo_cli.resolve_host(None) == 'http://envhost:9000'


def test_resolve_host_argument_beats_environment(monkeypatch):
    monkeypatch.setenv('GUFO_HOST', 'envhost:9000')
    assert gufo_cli.resolve_host('arghost:8081') == 'http://arghost:8081'


def test_resolve_host_normalises_scheme_and_trailing_slash():
    assert gufo_cli.resolve_host('https://zen:8080/') == 'https://zen:8080'


def test_parser_defaults():
    args = gufo_cli.build_parser().parse_args([])
    assert args.interval == 5.0
    assert args.host is None
    assert args.iterations is None
    assert args.no_locf is False
    assert args.no_legend is False
    assert args.web is False
    assert args.bind == '127.0.0.1'
    assert args.port == 8766
    assert args.history_retention == 86400.0
    assert args.open_browser is False


def test_parser_documents_the_gufomon_program_name():
    assert gufo_cli.build_parser().prog == 'gufomon'


def test_parse_builds_terminal_config_without_web():
    args = gufo_cli.build_parser().parse_args(['--host', 'zen:8080', '-i', '2'])
    telemetry, web = gufo_cli._parse(args)
    assert telemetry.base == 'http://zen:8080'
    assert telemetry.interval == 2.0
    assert web.enabled is False


def test_parse_builds_web_config_when_requested():
    args = gufo_cli.build_parser().parse_args(
        ['--web', '--host', 'zen:8080', '--port', '8800'])
    telemetry, web = gufo_cli._parse(args)
    assert telemetry.base == 'http://zen:8080'
    assert web.enabled is True
    assert web.port == 8800
    assert web.retention_seconds == 86400.0


@pytest.mark.parametrize('port', ['0', '70000'])
def test_web_mode_rejects_out_of_range_port(port):
    args = gufo_cli.build_parser().parse_args(['--web', '--port', port])
    with pytest.raises(argparse.ArgumentTypeError):
        gufo_cli._parse(args)


def test_terminal_mode_does_not_validate_web_port():
    args = gufo_cli.build_parser().parse_args(['--port', '0'])
    _, web = gufo_cli._parse(args)
    assert web.enabled is False


def test_parse_rejects_malformed_host():
    args = gufo_cli.build_parser().parse_args(['--host', 'ftp://zen'])
    with pytest.raises(argparse.ArgumentTypeError):
        gufo_cli._parse(args)


def test_open_browser_requires_web():
    args = gufo_cli.build_parser().parse_args(['--open-browser'])
    with pytest.raises(argparse.ArgumentTypeError):
        gufo_cli._parse(args)


@pytest.mark.parametrize('value', ['0', '-1'])
def test_rejects_non_positive_retention(value):
    with pytest.raises(SystemExit):
        gufo_cli.build_parser().parse_args(
            ['--history-retention', value])


def test_version_reports_gufomon_name(capsys):
    with pytest.raises(SystemExit) as excinfo:
        gufo_cli.main(['--version'])
    assert excinfo.value.code == 0
    assert 'gufomon' in capsys.readouterr().out


def test_web_mode_wires_identity_and_gufo_engine(monkeypatch):
    captured = {}

    def fake_serve(telemetry, web, identity=None, engine=None):
        captured.update(telemetry=telemetry, web=web,
                        identity=identity, engine=engine)
        return 0

    import olmon.web.server as web_server
    monkeypatch.setattr(web_server, 'serve', fake_serve)
    status = gufo_cli.main(['--web', '--host', 'zen:8080'])
    assert status == 0
    assert captured['identity'] is GUFOMON_IDENTITY
    assert isinstance(captured['engine'], GufoTelemetryEngine)
    assert captured['engine'].base == 'http://zen:8080'
    assert captured['telemetry'].base == 'http://zen:8080'
    assert captured['web'].enabled is True


def test_launcher_reopens_matching_server_without_starting_another(monkeypatch):
    """The menu launch path exits after reusing an existing server."""
    import olmon.web.server as web_server
    monkeypatch.setenv('INFER_INSIGHTS_REUSE_GUFOMON', '1')
    seen = []
    monkeypatch.setattr(web_server, '_reuse_gufo',
                        lambda telemetry, web: seen.append((telemetry.base, web.port)) or 0)
    monkeypatch.setattr(web_server, 'serve', lambda *_a, **_kw: pytest.fail('started another server'))
    assert gufo_cli.main(['--web', '--open-browser', '--host', 'zen:8080']) == 0
    assert seen == [('http://zen:8080', 8766)]


def test_terminal_mode_wires_identity_and_gufo_engine(monkeypatch):
    captured = {}

    def fake_run_terminal(telemetry, engine=None, identity=None):
        captured.update(telemetry=telemetry, engine=engine, identity=identity)
        return 0

    monkeypatch.setattr(gufo_cli, 'run_terminal', fake_run_terminal)
    status = gufo_cli.main(['--host', 'zen:8080', '-n', '3'])
    assert status == 0
    assert captured['identity'] is GUFOMON_IDENTITY
    assert isinstance(captured['engine'], GufoTelemetryEngine)
    assert captured['telemetry'].iterations == 3
