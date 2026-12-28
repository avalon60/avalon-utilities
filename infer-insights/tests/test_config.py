"""Tests for command-line value parsing and configuration validation."""
from __future__ import annotations

import argparse
import math

import pytest

from olmon import config
from olmon import cli


def test_positive_accepts_finite_numbers():
    assert config.positive('5') == 5.0
    assert config.positive('0.5') == 0.5
    assert config.positive('1e3') == 1000.0


def test_positive_rejects_non_positive_and_non_finite():
    for bad in ('0', '-1', 'abc', 'inf', 'nan'):
        with pytest.raises(argparse.ArgumentTypeError):
            config.positive(bad)


def test_count_accepts_positive_integers():
    assert config.count('1') == 1
    assert config.count('100') == 100


def test_count_rejects_zero_negative_and_floats():
    for bad in ('0', '-3', '2.5', 'x'):
        with pytest.raises(argparse.ArgumentTypeError):
            config.count(bad)


def test_url_for_adds_scheme_and_normalises_wildcards():
    assert config.url_for('127.0.0.1:11434') == 'http://127.0.0.1:11434'
    assert config.url_for('0.0.0.0:11434') == 'http://127.0.0.1:11434'
    assert config.url_for('http://example.com/') == 'http://example.com'
    assert config.url_for('https://example.com:9000') == 'https://example.com:9000'


@pytest.mark.parametrize(('host', 'expected'), [
    ('0.0.0.0', 'http://127.0.0.1:11434'),
    ('localhost', 'http://localhost:11434'),
    ('https://example.com', 'https://example.com:11434'),
    ('[::1]', 'http://[::1]:11434'),
    ('[::]', 'http://127.0.0.1:11434'),
    ('example.com:9000', 'http://example.com:9000'),
])
def test_olmon_uses_default_port_when_host_omits_one(monkeypatch, host, expected):
    monkeypatch.setenv('OLLAMA_HOST', host)
    telemetry, _ = cli._parse(cli.build_parser().parse_args([]))
    assert telemetry.base == expected


def test_explicit_host_uses_default_port(monkeypatch):
    monkeypatch.setenv('OLLAMA_HOST', 'ignored:1234')
    telemetry, _ = cli._parse(cli.build_parser().parse_args(['--host', 'localhost']))
    assert telemetry.base == 'http://localhost:11434'


def test_address_prefers_environment(monkeypatch):
    monkeypatch.setenv('OLLAMA_HOST', 'zen:11434')
    assert config.address() == 'zen:11434'


def test_address_falls_back_to_localhost(monkeypatch):
    monkeypatch.delenv('OLLAMA_HOST', raising=False)

    class NoPath:
        def __init__(self, path):
            self.path = path

        def read_text(self):
            raise OSError('no systemd unit')

    # Simulate a host with no ollama systemd unit so the documented default
    # is exercised regardless of the test machine's own service configuration.
    monkeypatch.setattr(config, 'Path', NoPath)
    monkeypatch.setattr(config.glob, 'glob', lambda pattern: [])
    assert config.address() == '127.0.0.1:11434'


def test_validate_config_accepts_valid_combination():
    config.validate_config(
        config.TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0),
        config.WebConfig(enabled=True, port=8765, retention_seconds=3600.0))


def test_validate_config_rejects_bad_base():
    with pytest.raises(argparse.ArgumentTypeError):
        config.validate_config(
            config.TelemetryConfig(base='not-an-url', interval=5.0),
            config.WebConfig())


def test_validate_config_rejects_bad_port_and_retention():
    base = config.TelemetryConfig(base='http://127.0.0.1:11434', interval=5.0)
    with pytest.raises(argparse.ArgumentTypeError):
        config.validate_config(base, config.WebConfig(enabled=True, port=70000))
    with pytest.raises(argparse.ArgumentTypeError):
        config.validate_config(base, config.WebConfig(retention_seconds=0.0))
    with pytest.raises(argparse.ArgumentTypeError):
        config.validate_config(base, config.WebConfig(retention_seconds=math.inf))
