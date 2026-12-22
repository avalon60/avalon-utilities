"""Presentation-agnostic value formatters shared by OLMON.

These helpers convert raw numbers into human-readable strings. They perform
no terminal rendering and depend only on the standard library, so they are
safe to use from the telemetry core, the terminal dashboard and tests.
"""
from __future__ import annotations

import datetime as dt
from typing import Any


def size(value: Any) -> str:
    """Format a byte count in binary units.

    Args:
        value: A non-negative byte count.

    Returns:
        A formatted size, or ``N/A`` when the value is not usable.
    """
    if not isinstance(value, (int, float)) or value < 0:
        return 'N/A'
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.1f} {unit}'
        value /= 1024
    return 'N/A'


def duration(seconds: float | None) -> str:
    """Format an elapsed or remaining duration.

    Args:
        seconds: A non-negative number of seconds.

    Returns:
        A compact duration string, or ``N/A`` when the value is unavailable.
    """
    if seconds is None:
        return 'N/A'
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return f'{seconds // 3600}h{seconds % 3600 // 60:02}m'
    if seconds >= 60:
        return f'{seconds // 60}m{seconds % 60:02}s'
    return f'{seconds}s'


def expiry(value: Any) -> str:
    """Calculate a model keep-alive from an ISO-8601 API expiry timestamp.

    Args:
        value: The ``expires_at`` value reported by the API.

    Returns:
        The remaining duration, clamped to zero, or ``N/A`` when unparseable.
    """
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return duration((stamp - dt.datetime.now(dt.timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 'N/A'
