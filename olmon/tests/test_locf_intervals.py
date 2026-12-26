"""Check event-time throughput in the packaged and standalone monitors."""
# Author: clive
# Date: 2026-12-26
# Description: Replay rate and completion records across sampling boundaries.
# Codex-assisted modified.
# Codex SDK reviewability guardrails followed.
from __future__ import annotations

import importlib.util
import io
import json
import math
import queue
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from olmon import cli
from olmon.core import telemetry
from olmon.core.models import Quality


RATE = 'n_gen = 20, tg = 9 t/s, tg_3s = 12'
FINAL = 'eval time = 2000 ms / 20 tokens (100 ms per token, 10 tokens per second)'
STOP = 'stop processing'


def record(engine, stamp, message, stream='runner', task=2):
    """Use source timestamps independent of the journal delivery time."""
    return {
        'MESSAGE': f'id 1 | task {task} | {message}',
        '_STREAM_ID': stream,
        '_SYSTEMD_INVOCATION_ID': 'service',
        '_BOOT_ID': engine.boot_id,
        '__MONOTONIC_TIMESTAMP': str(round(stamp * 1e6)),
    }


@pytest.fixture
def standalone():
    """Load the independent terminal script without launching its CLI."""
    path = Path(__file__).parents[1] / 'olmon.py'
    spec = importlib.util.spec_from_file_location('standalone_olmon', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=['terminal', 'web', 'standalone'])
def monitor(request, online_engine, telemetry_config, web_config, monkeypatch):
    """Start all entry points with the same monotonic clock and cadence."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 100.)
    if request.param == 'web':
        pytest.importorskip('fastapi')
        from olmon.web.service import TelemetryService

        return TelemetryService(telemetry_config, web_config).engine
    if request.param == 'terminal':
        return online_engine('http://localhost', 5)
    return request.getfixturevalue('standalone').Monitor()


def poll(engine, now, *events):
    """Replay the supplied batch at a specified poll time."""
    for event in events:
        engine.event(record(engine, *event))
    decode, _, held, _ = engine.chart_rates(now, True, True, True)
    return decode, held


@pytest.mark.parametrize('stop', [104, 106])
def test_rolling_rate_belongs_to_one_interval(monitor, monkeypatch, stop):
    """A completion never repeats a boundary reading or seeds an idle hold."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 120.)
    stamp = min(stop - 1, 105)
    batch = [(stamp, RATE)]
    if stop < 105:
        batch.append((stop, STOP))
    assert poll(monitor, 105, *batch) == (12, False)
    later = [(stop, STOP)] if stop > 105 else []
    assert poll(monitor, 110, *later) == (0, False)
    assert poll(monitor, 115) == (0, False)


def test_summary_only_has_no_rolling_rate(monitor, monkeypatch):
    """A non-empty evaluation proves work but supplies no rolling rate."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 120.)
    assert poll(monitor, 105, (101, 'processing task'), (103, FINAL),
                (104, STOP)) == (None, False)
    assert poll(monitor, 110) == (0, False)


def test_missing_reading_and_late_postscript(monitor, monkeypatch):
    """A release alone cannot supply a rate or authorise a subsequent hold."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 130.)
    assert poll(monitor, 105, (101, 'processing task'), (104, STOP)) == (None, False)
    assert poll(monitor, 110, (106, RATE)) == (0, False)
    assert poll(monitor, 115, (112, RATE, 'next')) == (12, False)


def test_boundary_freshness_and_concurrent_runner(monitor, monkeypatch):
    """An active runner keeps its own held value as another runner ends."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 130.)
    assert poll(monitor, 105, (105, RATE)) == (12, False)
    other = [(106, RATE, 'other'), (107, STOP, 'other')]
    assert poll(monitor, 110, *other) == (12, True)
    assert poll(monitor, 115, (111, STOP), (112, 'processing task', 'next'),
                (113, FINAL, 'next'), (114, STOP, 'next')) == (None, False)


def test_delayed_first_interval_correction(online_engine, monkeypatch):
    """The first retained interval keeps its actual left edge on replay."""
    now = 100.
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: now)
    engine = online_engine('http://localhost', 5)
    now = 105.
    engine.snapshot(1)
    engine.journal._records = [record(engine, 104, STOP), record(engine, 103, RATE)]
    now = 110.
    history = engine.snapshot(2).history
    assert history[0].generation == 12
    assert history[0].generation_quality == Quality.OBSERVED
    assert history[1].generation_quality == Quality.ZERO
    assert history[0] in engine._cycle_corrections


def test_final_timing_prevents_holds_before_release(monitor, monkeypatch):
    """A trailing slot release cannot lengthen the decode phase."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 130.)
    assert poll(monitor, 105, (103, RATE)) == (12, False)
    assert poll(monitor, 110, (106, FINAL)) == (0, False)
    assert poll(monitor, 115, (111, STOP)) == (0, False)


def test_prefill_hold_stops_at_decode_and_release(monitor, monkeypatch):
    """Only advancing prompt counters can seed a live prefill hold."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 130.)
    monitor.event(record(monitor, 101, 'processing task'))
    progress = 'prompt processing progress n_tokens = 100 n_past = '
    monitor.event(record(monitor, 102, progress + '10'))
    monitor.event(record(monitor, 105, progress + '40'))
    assert monitor.chart_rates(105, True, True, True) == (0, 10, False, False)
    assert monitor.chart_rates(110, True, True, True) == (0, 10, False, True)
    monitor.event(record(monitor, 111, RATE))
    assert monitor.chart_rates(115, True, True, True) == (12, 0, False, False)
    monitor.event(record(monitor, 116, STOP))
    assert monitor.chart_rates(120, True, True, True) == (0, 0, False, False)


def test_delayed_stop_corrects_hold_to_idle(online_engine, monkeypatch):
    """Completion delivered late corrects every affected held point."""
    now = 100.
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: now)
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [record(engine, 103, RATE)]
    now = 105.
    engine.snapshot(2)
    now = 110.
    assert engine.snapshot(3).history[-1].generation_quality == Quality.CARRIED_FORWARD
    engine.journal._records = [record(engine, 104, STOP)]
    now = 115.
    history = engine.snapshot(4).history
    assert [sample.generation for sample in history[1:]] == [12, 0, 0]
    assert history[2] in engine._cycle_corrections


def test_polling_at_fixed_event_times(monitor, monkeypatch):
    """A finer cadence splits holds without changing the measured value."""
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 130.)
    assert poll(monitor, 102, (101, RATE)) == (12, False)
    assert poll(monitor, 103) == (12, True)
    assert poll(monitor, 105, (104, STOP)) == (0, False)


@pytest.mark.parametrize('cadence', [1, 5])
def test_same_zen_trace_in_terminal_and_web(
        online_engine, monkeypatch, web_config, cadence):
    """Feed the same captured journal and model identity to both collectors."""
    pytest.importorskip('fastapi')
    from olmon.config import TelemetryConfig
    from olmon.web.service import TelemetryService

    fixture = Path(__file__).parent / 'fixtures/zen-context-telemetry.jsonl'
    records = [json.loads(line) for line in fixture.read_text().splitlines()]
    records = [r for r in records if 'task 4395 ' in r['MESSAGE']]
    assert len(records) == 105
    model = {'name': 'fixture', 'context_length': 153600}
    monkeypatch.setattr(telemetry, 'get_models', lambda base: ([model], True))
    start = int(records[0]['__MONOTONIC_TIMESTAMP']) / 1e6 - 1
    end = int(records[-1]['__MONOTONIC_TIMESTAMP']) / 1e6
    now = start - cadence
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: now)
    config = TelemetryConfig(base='http://localhost', interval=cadence)
    terminal = online_engine(config.base, cadence)
    service = TelemetryService(config, web_config)
    for index, event in enumerate(records):
        event.update(_BOOT_ID=terminal.boot_id, _STREAM_ID='runner',
                     _SYSTEMD_INVOCATION_ID='fixture', __CURSOR=f'{index:06d}')
    # Record every tick, including points evicted by the terminal's limit.
    frames = []
    pending = iter(records)
    next_event = next(pending)
    for index in range(math.ceil((end - start) / cadence) + 3):
        now = start + index * cadence
        while (next_event and
               int(next_event['__MONOTONIC_TIMESTAMP']) <= now * 1e6):
            for engine in (terminal, service.engine):
                engine.journal._records.append(next_event)
            next_event = next(pending, None)
        frames.append(terminal.snapshot(index + 1).history[-1])
        service.engine.snapshot(index + 1)
        web_point = service.history_dicts()[-1]
        # Wall-clock display times differ across the two collectors.
        web_point.pop('wall_ms')
        assert web_point == {k: v for k, v in vars(frames[-1]).items()
                             if k != 'wall_ms'}

    counts = Counter(p.generation_quality for p in frames)
    assert counts[Quality.CARRIED_FORWARD] == (3 if cadence == 1 else 0)
    observed = [p.generation for p in frames
                if p.generation_quality == Quality.OBSERVED]
    assert observed == ([18.08, 15.71] if cadence == 1 else [15.71])
    assert sum(p.prefill_quality == Quality.CARRIED_FORWARD for p in frames) == (
        5 if cadence == 1 else 0)
    assert frames[-1].generation == 0
    assert frames[-1].prefill == 0
    assert frames[-1].context is None
    occupied = sum(p.context is not None for p in frames)
    assert occupied == (120 if cadence == 1 else 24)


def test_standalone_new_prompt_cannot_inherit_average(standalone, monkeypatch):
    """A reconstructed prefill interval cannot seed the next operation."""
    now = 100.
    monkeypatch.setattr(standalone.time, 'monotonic', lambda: now)
    monkeypatch.setattr(standalone, 'api', lambda base, path: (
        {'models': [{'name': 'zen', 'context_length': 8192}]}
        if path == '/api/ps' else {'version': 'test'}))
    engine = standalone.Monitor()
    monkeypatch.setattr(engine, 'resources', lambda: [])
    journal = SimpleNamespace(events=queue.Queue(), status='following')
    standalone.render(engine, journal, 'http://localhost', 1, 5)
    prompt = 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'
    journal.events.put(record(engine, 101, prompt))
    now = 105.
    standalone.render(engine, journal, 'http://localhost', 2, 5)
    timing = ('prompt eval time = 5000 ms / 50 tokens '
              '(100 ms per token, 10 tokens per second)')
    journal.events.put(record(engine, 106, timing))
    journal.events.put(record(engine, 107, STOP))
    journal.events.put(record(engine, 108, prompt, task=3))
    now = 110.
    standalone.render(engine, journal, 'http://localhost', 3, 5)
    assert 105 in engine.reconstructed
    assert engine.history[1][3] == 10
    assert engine.history[2][3] is None
    assert not engine.history[2][5]


@pytest.mark.parametrize('entry', ['packaged', 'standalone'])
def test_display_keys_preserve_sample_and_deadline(
        entry, standalone, online_engine, monkeypatch):
    """Two LOCF presses and a legend change redraw one five-second sample."""
    clock = 100.
    keys = iter(['l', 'h', 'l'])
    polls = []
    output = io.StringIO()

    def read_key(wait):
        nonlocal clock
        clock += wait
        return next(keys, None)

    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock)
    monkeypatch.setattr(cli.sys, 'stdout', output)
    if entry == 'packaged':
        class Keyboard:
            enabled = True

            def enter(self):
                pass

            def exit(self):
                pass

            def read_key(self, wait):
                return read_key(wait)

        engine = online_engine('http://localhost', 5)
        snapshot = engine.snapshot

        def sample(number):
            polls.append(clock)
            return snapshot(number)

        monkeypatch.setattr(engine, 'snapshot', sample)
        monkeypatch.setattr(cli, 'TelemetryEngine', lambda *a, **kw: engine)
        monkeypatch.setattr(cli, 'KeyHandler', lambda stream: Keyboard())
        assert cli.main(['-n', '2', '-i', '5']) == 0
    else:
        def api(base, path):
            if path == '/api/ps':
                polls.append(clock)
                return {'models': []}
            return {'version': 'test'}

        def ready(readers, writers, errors, wait):
            nonlocal key
            key = read_key(wait)
            return (readers if key else [], [], [])

        journal = SimpleNamespace(events=queue.Queue(), status='following',
                                  close=lambda: None)
        monkeypatch.setattr(standalone, 'Journal', lambda: journal)
        monkeypatch.setattr(standalone, 'api', api)
        monkeypatch.setattr(standalone.Monitor, 'resources', lambda self: [])
        monkeypatch.setattr(standalone.sys, 'argv', ['olmon.py', '-n', '2', '-i', '5'])
        monkeypatch.setattr(standalone.sys, 'stdin', SimpleNamespace(
            isatty=lambda: True, fileno=lambda: 0))
        monkeypatch.setattr(standalone.termios, 'tcgetattr', lambda stream: None)
        monkeypatch.setattr(standalone.tty, 'setcbreak', lambda fd: None)
        monkeypatch.setattr(standalone.select, 'select', ready)
        monkeypatch.setattr(standalone.os, 'read', lambda fd, size: key.encode())
        key = None
        assert standalone.main() == 0

    assert polls == pytest.approx([100., 105.])
    lines = output.getvalue().splitlines()
    assert [line.split('Sample ')[-1] for line in lines if 'Sample ' in line] == [
        '1', '1', '1', '1', '2']
    assert ['LOCF: ON' in line for line in lines if 'HISTORY' in line] == [
        True, False, False, True, True]
