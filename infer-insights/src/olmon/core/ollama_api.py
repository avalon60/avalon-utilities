"""Read-only Ollama HTTP API access.

This module wraps the small number of Ollama endpoints OLMON reads. It uses
only the standard library and never issues mutating calls.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class OllamaError(Exception):
    """Raised when an Ollama API call cannot be interpreted."""


def api(base: str, path: str) -> dict[str, Any]:
    """Read one structured Ollama API endpoint.

    Args:
        base: The HTTP base URL of the Ollama service.
        path: The endpoint path to request.

    Returns:
        The decoded JSON object.

    Raises:
        OllamaError: If the response is not a JSON object.
        OSError: If the service is unreachable.
    """
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + path, timeout=2) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise OllamaError('unexpected API response')
    return data


def get_models(base: str) -> tuple[list[dict[str, Any]], bool]:
    """Return loaded models and whether the API is available.

    Args:
        base: The HTTP base URL of the Ollama service.

    Returns:
        A pair of the model list and an availability flag.
    """
    try:
        data = api(base, '/api/ps')
    except (OSError, urllib.error.URLError, OllamaError, ValueError):
        return [], False
    models = data.get('models')
    if not isinstance(models, list):
        return [], False
    return models, True


def get_version(base: str, available: bool = True) -> str:
    """Return the Ollama version when reachable, otherwise ``Unknown``.

    Args:
        base: The HTTP base URL of the Ollama service.
        available: Whether the service was already confirmed reachable.

    Returns:
        The version string, or ``Unknown``.
    """
    if not available:
        return 'Unknown'
    try:
        return str(api(base, '/api/version').get('version') or 'Unknown')
    except (OSError, urllib.error.URLError, OllamaError, ValueError):
        return 'Unknown'
