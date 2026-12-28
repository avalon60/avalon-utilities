"""Tests for the journal follower.

``journalctl`` is never required: the subprocess is stubbed, and the reader
thread is exercised against an in-memory stream of JSON lines.
"""
from __future__ import annotations

import time

import pytest

import olmon.core.journal as journal
from olmon.core.journal import Journal


def _no_journalctl(monkeypatch):
    def raise_oserror(*args, **kwargs):
        raise OSError('journalctl unavailable')

    monkeypatch.setattr(journal.subprocess, 'Popen', raise_oserror)


def test_journal_degrades_when_journalctl_missing(monkeypatch):
    _no_journalctl(monkeypatch)
    j = Journal()
    assert j.status == 'unavailable'
    assert j.process is None
    j.close()  # Must be a safe no-op.


def test_drain_returns_queued_records_in_order(monkeypatch):
    _no_journalctl(monkeypatch)
    j = Journal()
    j.events.put({'a': 1})
    j.events.put({'b': 2})
    assert j.drain() == [{'a': 1}, {'b': 2}]
    assert j.drain() == []


def test_reader_collects_valid_lines_and_skips_bad(monkeypatch):
    class FakeStream:
        def __init__(self, lines):
            self._lines = list(lines)
            self.closed = False

        def __iter__(self):
            return iter(self._lines)

        def close(self):
            self.closed = True

    class FakeProc:
        def __init__(self):
            self.stdout = FakeStream(['{"x": 1}', '{"y": 2}', 'not-json'])
            self.terminated = False

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    fake = FakeProc()
    monkeypatch.setattr(journal.subprocess, 'Popen',
                        lambda *a, **k: fake)
    j = Journal()

    # Wait (without consuming) until the reader has queued both valid records.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and j.events.qsize() < 2:
        time.sleep(0.02)
    records = j.drain()
    assert records == [{'x': 1}, {'y': 2}]
    # The finite stream ended, so the follower reports it has stopped.
    assert j.status == 'stopped or permission denied'
    j.close()
    assert fake.terminated is True
