"""Verify OLMON-5 occupancy across real and synthetic source-time traces."""
# Author: clive
# Date: 2026-12-24
# Description: Replay redacted b12734 counters through both telemetry paths.
# Codex-assisted generated.
# Codex SDK reviewability guardrails followed.
import importlib.util
import json
from pathlib import Path

import pytest

from olmon.core.models import Quality
from olmon.terminal.renderer import render


@pytest.fixture(params=['packaged', 'standalone'])
def parser(request, offline_engine, monkeypatch):
    """Exercise the public ingestion entry points of both independent parsers."""
    if request.param == 'packaged':
        return offline_engine('http://localhost', 5)
    spec = importlib.util.spec_from_file_location(
        'standalone_olmon', Path(__file__).parents[1] / 'olmon.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Monitor()


def record(engine, stamp, message, task='2', stream='runner'):
    return {'MESSAGE': f'id 0 | task {task} | ' + message,
            '_BOOT_ID': engine.boot_id, '_SYSTEMD_INVOCATION_ID': 'service',
            '_STREAM_ID': stream, '__MONOTONIC_TIMESTAMP': str(int(stamp * 1e6))}


def send(engine, stamp, message, **kwargs):
    engine.event(record(engine, stamp, message, **kwargs))
    return engine.requests[('runner', '0', kwargs.get('task', '2'))]


def test_cached_progress_generation_and_compaction(parser, monkeypatch):
    """Cache positions and generation baselines count each token once."""
    monkeypatch.setattr('time.monotonic', lambda: 1000)
    send(parser, 100, 'new prompt, n_ctx_slot = 153600 task.n_tokens = 59349')
    for stamp, count in [(101, 33792), (102, 34304), (103, 34816)]:
        send(parser, stamp, f'cached n_tokens = {count}, memory_seq_rm')
    req = send(parser, 104, 'prompt processing, n_tokens = 1536, progress = 0.60, t = 5 s / 300 tokens per second')
    assert req['context'] == round(59349 * 0.60)
    assert 'cached_prefix' not in req
    req = send(parser, 105, 'prompt processing, n_tokens = 25553, progress = 1.00, t = 106 s / 238 tokens per second')
    assert req['context'] == 59349
    assert req['state'] == 'prompt'
    req = send(parser, 106, 'n_gen = 101, tg = 18 t/s, tg_3s = 18')
    assert req['context'] == 59349
    assert req['context_generation_base'] == 0
    req = send(parser, 107, 'slot context shift, n_keep = 4, n_left = 59446, n_discard = 30000')
    assert req['context'] == 29450
    assert req['context_generation_base'] == 101
    req = send(parser, 108, 'n_gen = 111, tg = 18 t/s, tg_3s = 18')
    selected, _, _ = parser._select_context(('model', None, 153600, 'service'), 0, 107)
    assert selected == (29460, 153600)
    send(parser, 109, 'context reset')
    req = send(parser, 110, 'n_gen = 121, tg = 18 t/s, tg_3s = 18')
    assert req['context'] is None


def test_progress_fallback_zero_missing_and_boundaries(parser, monkeypatch):
    """Headers and rounded zero remain unknown; request boundaries isolate data."""
    monkeypatch.setattr('time.monotonic', lambda: 1000)
    req = send(parser, 100, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 1000')
    assert req['context'] is None
    req = send(parser, 101, 'prompt processing, n_tokens = 1, progress = 0.00, t = 3 s / 1 tokens per second')
    assert req['context'] is None
    req = send(parser, 102, 'prompt processing, n_tokens = 100, progress = 0.10, t = 4 s / 25 tokens per second')
    assert req['context'] == 100
    send(parser, 103, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 50')
    assert parser.requests[('runner', '0', '2')]['context'] is None
    req = send(parser, 104, 'cached n_tokens = 0, memory_seq_rm')
    assert req['context'] == 0
    req = send(parser, 105, 'prompt processing, n_tokens = 40, progress = 0.10, t = 4 s / 25 tokens per second')
    assert req['context'] is None


def test_real_zen_replay(parser, monkeypatch):
    """Real cached, uncached and restored traces agree with the pinned runner."""
    monkeypatch.setattr('time.monotonic', lambda: 400000)
    fixture = Path(__file__).with_name('fixtures') / 'zen-context-telemetry.jsonl'
    first = {}
    restored = False
    following_cache = False
    generation = {}
    for index, line in enumerate(fixture.read_text().splitlines()):
        entry = json.loads(line)
        # Supplied fixture deliberately omits private journald identity. Replay
        # supplies a single synthetic identity while preserving source clocks.
        entry.update(_BOOT_ID=parser.boot_id, _SYSTEMD_INVOCATION_ID='zen-replay',
                     _STREAM_ID='zen-runner', __CURSOR=f'replay-{index:06d}')
        parser.event(entry)
        message = entry['MESSAGE']
        for task in ('4395', '3418', '2429'):
            req = parser.requests.get(('zen-runner', '0', task))
            if req is None or f'task {task}' not in message:
                continue
            if 'prompt processing,' in message and task not in first:
                first[task] = req['context']
            if task == '2429' and 'restored context checkpoint' in message:
                assert req['context'] == 87749
                restored = True
            if task == '4395' and 'cached n_tokens = 35328,' in message:
                assert req['context'] == 35328
                following_cache = True
            if 'n_gen =' in message:
                generation[task] = req['context'] + req['tokens'] - req.get('context_generation_base', 0)
    assert first['4395'] == round(59349 * 0.60)
    assert first['3418'] > 0
    assert restored and following_cache
    assert generation['4395'] == 59349 + 149


def test_delayed_context_snapshot_terminal_and_quality(online_engine, monkeypatch):
    """Late occupancy corrects history and serialises with the same provenance."""
    clock = [100.0]
    monkeypatch.setattr('time.monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    clock[0] = 105
    engine.snapshot(2)
    engine.journal._records = [
        record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        record(engine, 103, 'prompt processing, n_tokens = 25, progress = 0.25, t = 3 s / 8 tokens per second')]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[1].context == 100 * 25 / 8192
    assert snapshot.history[1].context_quality == Quality.CALCULATED
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD
    assert snapshot.models[0].context_quality == 'retained'
    serial = snapshot.to_dict()
    assert serial['history'][1]['context_quality'] == 'calculated'
    assert serial['models'][0]['context_used'] == 25
    assert any(point.context_quality == Quality.CALCULATED for point in engine._cycle_corrections)
    output = '\n'.join(render(snapshot, width=120, colour=False, unicode=False))
    assert '~25' in output and 'Last used' in output
    assert 'fresh estimate' in output and 'retained estimate' in output


def test_standalone_render_preserves_source_time_and_unknown_gaps(monkeypatch):
    """The independent terminal corrects history without refreshing old evidence."""
    import queue
    from types import SimpleNamespace

    spec = importlib.util.spec_from_file_location(
        'standalone_render', Path(__file__).parents[1] / 'olmon.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    clock = [100.0]
    monkeypatch.setattr(module.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(module, 'api', lambda base, path: (
        {'models': [{'name': 'zen', 'context_length': 8192}]}
        if path == '/api/ps' else {'version': 'test'}))
    engine = module.Monitor()
    monkeypatch.setattr(engine, 'resources', lambda: [])
    journal = SimpleNamespace(events=queue.Queue(), status='following')
    module.render(engine, journal, 'http://localhost', 1, 5)
    clock[0] = 105
    module.render(engine, journal, 'http://localhost', 2, 5)
    journal.events.put(record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'))
    journal.events.put(record(engine, 103, 'prompt processing, n_tokens = 25, progress = 0.25, t = 3 s / 8 tokens per second'))
    clock[0] = 110
    output = '\n'.join(module.render(engine, journal, 'http://localhost', 3, 5))
    assert engine.history[1][1] == 25 / 8192 * 100
    assert engine.history[-1][2] is True
    assert 'Last used' in output and '~25' in output
    journal.events.put(record(engine, 111, 'context reset'))
    clock[0] = 115
    module.render(engine, journal, 'http://localhost', 4, 5)
    assert engine.history[-1][1] is None


def test_shift_accounts_for_unlogged_generation_and_repeated_shifts(parser, monkeypatch):
    """The shift count includes tokens generated after the last n_gen log."""
    monkeypatch.setattr('time.monotonic', lambda: 1000)
    send(parser, 100, 'new prompt, n_ctx_slot = 1000 task.n_tokens = 100')
    send(parser, 101, 'n_gen = 10, tg = 5 t/s, tg_3s = 5')
    req = send(parser, 102, 'slot context shift, n_keep = 4, n_left = 111, n_discard = 50')
    assert req['context'] == 65
    assert req['context_generation_base'] == 15
    req = send(parser, 103, 'n_gen = 20, tg = 5 t/s, tg_3s = 5')
    assert parser._context_used(req) == 70
    req = send(parser, 104, 'slot context shift, n_keep = 4, n_left = 71, n_discard = 30')
    assert req['context'] == 45
    assert req['context_generation_base'] == 25
    req = send(parser, 105, 'n_gen = 30, tg = 5 t/s, tg_3s = 5')
    assert parser._context_used(req) == 50


def test_shift_without_compatible_anchor_does_not_invent_generation(parser, monkeypatch):
    """An absolute shifted position cannot identify an unknown generation delta."""
    monkeypatch.setattr('time.monotonic', lambda: 1000)
    send(parser, 100, 'new prompt, n_ctx_slot = 1000 task.n_tokens = 100')
    send(parser, 101, 'context reset')
    send(parser, 102, 'n_gen = 10, tg = 5 t/s, tg_3s = 5')
    req = send(parser, 103, 'slot context shift, n_keep = 4, n_left = 111, n_discard = 50')
    assert req['context_generation_base'] is None
    req = send(parser, 104, 'n_gen = 20, tg = 5 t/s, tg_3s = 5')
    assert parser._context_used(req) == 65
    selected, held, _ = parser._select_context(('model', None, 1000, 'service'), 0, 103.5)
    assert selected == (65, 1000)
    assert held


@pytest.mark.parametrize('omit_initial', [False, True])
def test_missing_initial_cache_never_invents_a_retained_prefix(parser, monkeypatch, omit_initial):
    """A later cache trace includes new work and cannot be a prefix anchor."""
    monkeypatch.setattr('time.monotonic', lambda: 1000)
    send(parser, 100, 'new prompt, n_ctx_slot = 153600 task.n_tokens = 59349')
    if not omit_initial:
        send(parser, 101, 'cached n_tokens = 33792, memory_seq_rm')
    send(parser, 102, 'cached n_tokens = 34304, memory_seq_rm')
    req = send(parser, 103, 'prompt processing, n_tokens = 1536, progress = 0.60, t = 5 s / 300 tokens per second')
    assert req['context'] == round(59349 * 0.60)
    assert 'cached_prefix' not in req
    req = send(parser, 104, 'cached n_tokens = 35328, memory_seq_rm')
    assert req['context'] == 35328
