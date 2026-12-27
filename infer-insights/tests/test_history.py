"""Tests for bounded, time-retained history management."""
from __future__ import annotations

from olmon.core.history import TERMINAL_VISIBLE_MAX, HistoryBuffer
from olmon.core.models import ThroughputSample


def sample(ts: float, prefill=None):
    return ThroughputSample(ts, None, 'unknown', prefill,
                            'unknown' if prefill is not None else 'unknown',
                            None, 'unknown', wall_ms=int(ts * 1000))


def test_terminal_visible_max_is_sixty():
    assert TERMINAL_VISIBLE_MAX == 60


def test_count_bound_evicts_oldest():
    buf = HistoryBuffer(maxlen=3)
    for i in range(1, 6):
        buf.append(sample(float(i)))
    assert len(buf) == 3
    assert [s.timestamp for s in buf.items()] == [3.0, 4.0, 5.0]


def test_retention_evicts_by_age():
    buf = HistoryBuffer(maxlen=100, retention_seconds=10)
    buf.append(sample(0.0))
    buf.append(sample(5.0))
    buf.append(sample(20.0))
    # Samples older than (20 - 10) = 10 seconds are dropped.
    assert [s.timestamp for s in buf.items()] == [20.0]


def test_tail_returns_most_recent():
    buf = HistoryBuffer(maxlen=10)
    for i in range(1, 6):
        buf.append(sample(float(i)))
    assert [s.timestamp for s in buf.tail(2)] == [4.0, 5.0]
    assert [s.timestamp for s in buf.tail(99)] == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_find_by_timestamp():
    buf = HistoryBuffer(maxlen=10)
    for i in (1.0, 2.0, 3.0):
        buf.append(sample(i))
    assert buf.find(2.0) is buf.items()[1]
    assert buf.find(99.0) is None


def test_samples_are_mutable_for_corrections():
    buf = HistoryBuffer(maxlen=10)
    first = sample(1.0)
    buf.append(first)
    buf.find(1.0).prefill = 42.0  # In-place retrospective correction.
    assert buf.items()[0].prefill == 42.0


def test_clear():
    buf = HistoryBuffer(maxlen=10)
    buf.append(sample(1.0))
    buf.clear()
    assert len(buf) == 0
