"""Configuration and command-line value parsing for OLMON.

This module holds the pure command-line argument types and the data classes
that carry configuration between the command-line interface, the telemetry
core and the presentation layers. It deliberately depends only on the
standard library so that terminal mode never requires web dependencies.
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def positive(value: str) -> float:
    """Parse a positive, finite number.

    Args:
        value: A user-supplied string.

    Returns:
        The parsed positive, finite float.

    Raises:
        argparse.ArgumentTypeError: If the value is not a positive, finite number.
    """
    try:
        result = float(value)
        if not 0 < result < float('inf'):
            raise ValueError
        return result
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a positive finite number') from exc


def count(value: str) -> int:
    """Parse a positive integer iteration count.

    Args:
        value: A user-supplied string.

    Returns:
        The parsed positive integer.

    Raises:
        argparse.ArgumentTypeError: If the value is not a positive integer.
    """
    try:
        result = int(value)
        if result < 1:
            raise ValueError
        return result
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a positive integer') from exc


def address() -> str:
    """Find the configured local service address.

    Resolution order: the ``OLLAMA_HOST`` environment variable, then the local
    ``ollama`` systemd unit and its drop-in configuration, then localhost.

    Returns:
        A host address suitable for the Ollama HTTP API.
    """
    if os.environ.get('OLLAMA_HOST'):
        return os.environ['OLLAMA_HOST']
    # systemd processes drop-ins in lexical order; later assignments override earlier ones.
    files = ['/etc/systemd/system/ollama.service'] + sorted(
        glob.glob('/etc/systemd/system/ollama.service.d/*.conf'))
    result = ''
    for path in files:
        try:
            for line in Path(path).read_text().splitlines():
                match = re.search(r'\bOLLAMA_HOST=([^\s"\']+)', line)
                if line.lstrip().startswith('Environment=') and match:
                    result = match.group(1)
        except OSError:
            pass
    return result or '127.0.0.1:11434'


def url_for(host: str, default_port: int | None = None) -> str:
    """Normalise a host to an HTTP base URL.

    Args:
        host: A host, optionally with a scheme, port or trailing slash.
        default_port: Port to use when the host has no explicit port.

    Returns:
        A normalised ``http(s)://`` base URL with a usable loopback host.
    """
    host = host.strip().rstrip('/')
    if '://' not in host:
        host = 'http://' + host
    host = re.sub(r'^(https?://)(?:0\.0\.0\.0|\[::\])(?=[:/]|$)', r'\g<1>127.0.0.1', host)
    if default_port is not None:
        try:
            parts = urlsplit(host)
            if parts.hostname and parts.port is None:
                host = urlunsplit(parts._replace(netloc=f'{parts.netloc}:{default_port}'))
        except ValueError:
            pass  # Leave malformed ports to the existing configuration validation.
    return host


@dataclass(frozen=True)
class TelemetryConfig:
    """Settings that govern the shared telemetry core and terminal mode."""

    base: str
    interval: float
    stale_after: float = math.inf
    locf: bool = True
    show_legend: bool = True
    iterations: int | None = None

    @property
    def host(self) -> str:
        """Return the configured Ollama API base URL."""
        return self.base


@dataclass(frozen=True)
class WebConfig:
    """Settings that govern the optional web dashboard."""

    enabled: bool = False
    bind: str = '127.0.0.1'
    port: int = 8765
    retention_seconds: float = 86400.0
    open_browser: bool = False


def validate_config(telemetry: TelemetryConfig, web: WebConfig) -> None:
    """Reject invalid argument combinations with a clear error.

    Args:
        telemetry: The shared/terminal configuration.
        web: The optional web configuration.

    Raises:
        argparse.ArgumentTypeError: If the combination is invalid.
    """
    if not re.match(r'^https?://[^/\s]+$', telemetry.base):
        raise argparse.ArgumentTypeError(
            'Ollama host must be an HTTP(S) address, optionally including a port')
    if web.open_browser and not web.enabled:
        raise argparse.ArgumentTypeError('--open-browser requires --web')
    if web.enabled and not 0 < web.port < 65536:
        raise argparse.ArgumentTypeError('web port must be between 1 and 65535')
    if web.retention_seconds <= 0 or not math.isfinite(web.retention_seconds):
        raise argparse.ArgumentTypeError('history retention must be a positive finite number')
