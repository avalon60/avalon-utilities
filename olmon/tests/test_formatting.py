"""Tests for the presentation-agnostic value formatters."""
from __future__ import annotations

from olmon.core import formatting


def test_size_formats_binary_units():
    assert formatting.size(0) == '0.0 B'
    assert formatting.size(1023) == '1023.0 B'
    assert formatting.size(1024) == '1.0 KiB'
    assert formatting.size(1024 * 1024) == '1.0 MiB'
    assert formatting.size(1024 ** 3) == '1.0 GiB'


def test_size_rejects_non_usable_values():
    assert formatting.size(None) == 'N/A'
    assert formatting.size(-5) == 'N/A'
    assert formatting.size('10') == 'N/A'


def test_duration_formats_each_range():
    assert formatting.duration(None) == 'N/A'
    assert formatting.duration(0) == '0s'
    assert formatting.duration(45) == '45s'
    assert formatting.duration(60) == '1m00s'
    assert formatting.duration(3600) == '1h00m'


def test_duration_clamps_negative_to_zero():
    assert formatting.duration(-10) == '0s'


def test_expiry_parses_iso8601_and_rejects_bad():
    import re
    assert formatting.expiry('garbage') == 'N/A'
    assert formatting.expiry(None) == 'N/A'
    # A far-future expiry must report a multi-hour remaining duration.
    assert re.fullmatch(r'\d+h\d{2}m', formatting.expiry('2099-01-01T00:00:00Z'))


def test_expiry_clamps_past_to_zero():
    assert formatting.expiry('2000-01-01T00:00:00Z') == '0s'
