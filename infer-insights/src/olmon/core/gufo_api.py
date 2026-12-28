# Author: clive
# Date: 2026-12-28
# Description: Added read-only /props access for the server's effective
# runtime context capacity and session count.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Read-only Gufo HTTP API access.

This module wraps the small number of Gufo endpoints GufoMon reads:
``/health``, ``/v1/models``, ``/props`` and the Prometheus ``/metrics``
scrape. It uses only the standard library and never issues mutating
calls, so a monitor can never start, stop, reconfigure or unload the
monitored server.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from olmon.core.prometheus import MetricFamily, parse_prometheus


class GufoError(Exception):
    """Raised when a Gufo API response cannot be interpreted."""


def http_get(base: str, path: str, timeout: float = 2.0) -> str:
    """Fetch one path from the Gufo HTTP API.

    Args:
        base: The HTTP base URL of the Gufo service.
        path: The endpoint path to request.
        timeout: Socket timeout in seconds.

    Returns:
        The decoded response body.

    Raises:
        GufoError: If the response is not valid UTF-8 text.
        OSError: If the service is unreachable or returns an HTTP error.
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + path, timeout=timeout) as response:
        data = response.read()
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise GufoError('non-UTF-8 response') from exc


def get_health(base: str) -> tuple[bool, str]:
    """Report whether the Gufo server answers its health endpoint.

    Args:
        base: The HTTP base URL of the Gufo service.

    Returns:
        A pair of the availability flag and the reported status text
        (empty when unavailable or unparseable).
    """
    try:
        body = http_get(base, '/health')
    except (OSError, urllib.error.URLError, GufoError, ValueError):
        return False, ''
    try:
        data = json.loads(body)
    except ValueError:
        return True, ''
    if not isinstance(data, dict):
        return True, ''
    status = data.get('status')
    return True, str(status) if status else ''


def get_models(base: str) -> tuple[list[dict[str, Any]], bool]:
    """Return the models the Gufo server is configured to serve.

    The list reflects server configuration, not live load state; callers
    must not treat it as proof that a model is actively serving.

    Args:
        base: The HTTP base URL of the Gufo service.

    Returns:
        A pair of the model list and an availability flag.
    """
    try:
        body = http_get(base, '/v1/models')
    except (OSError, urllib.error.URLError, GufoError, ValueError):
        return [], False
    try:
        data = json.loads(body)
    except ValueError:
        return [], False
    models = data.get('data') if isinstance(data, dict) else None
    if not isinstance(models, list):
        return [], False
    return [m for m in models if isinstance(m, dict)], True


def get_props(base: str) -> tuple[Optional[dict[str, Any]], bool]:
    """Return the Gufo server's live runtime properties.

    ``GET /props`` is a documented Gufo status route reporting the served
    model, build, session count and per-session context in llama-server's
    shape. Because it reflects the running server, it is the authoritative
    source for the effective runtime context capacity (``n_ctx``) and the
    configured session count (``total_slots``), unlike the static model
    entry served by ``/v1/models``.

    Args:
        base: The HTTP base URL of the Gufo service.

    Returns:
        A pair of the properties dictionary (or ``None``) and an
        availability flag.
    """
    try:
        body = http_get(base, '/props')
    except (OSError, urllib.error.URLError, GufoError, ValueError):
        return None, False
    try:
        data = json.loads(body)
    except ValueError:
        return None, False
    return (data, True) if isinstance(data, dict) else (None, False)


def get_metrics(base: str) -> tuple[dict[str, MetricFamily], bool]:
    """Scrape and parse the Prometheus metrics endpoint.

    Args:
        base: The HTTP base URL of the Gufo service.

    Returns:
        A pair of the parsed metric families and an availability flag.
    """
    try:
        body = http_get(base, '/metrics')
    except (OSError, urllib.error.URLError, GufoError, ValueError):
        return {}, False
    return parse_prometheus(body), True


def served_model(models: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Return the primary served model entry, when exactly one is listed.

    Args:
        models: The raw ``/v1/models`` data list.

    Returns:
        The first model dictionary, or ``None`` when the list is empty.
        The first entry is the server's primary served model.
    """
    return models[0] if models else None
