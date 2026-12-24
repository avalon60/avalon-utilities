"""Regression tests for terminal dashboard rendering.

These lock in the preserved terminal behaviour: header, model/request sections,
the adaptive context scale, the LOCF hint, the legend, the footer, and the
clean separation of colour on/off output.
"""
from __future__ import annotations

import time

from olmon.core.models import (ContextScale, HostInfo, ModelInfo,
                              Quality, RequestInfo, Snapshot, ThroughputSample)
from olmon.terminal.renderer import render


def _host(online=True, activity='Generating', role='green'):
    return HostInfo('host', '12:00:00', 'http://127.0.0.1', '0.34.2',
                    online, activity, role, 5.0, 3, 'following')


def _samples(n=5):
    return [ThroughputSample(float(i), 10.0, 'observed', 20.0, 'observed',
                             42.0, 'observed', int(time.time() * 1000))
            for i in range(1, n + 1)]


def _snapshot(**kw):
    base = dict(host=_host(), models=[], requests=[], history=_samples(),
                context_scale=ContextScale(40.0, 45.0, 42.0, False))
    base.update(kw)
    return Snapshot(**base)


def test_render_returns_plain_lines():
    lines = render(_snapshot(), width=88, colour=False, unicode=False)
    assert lines
    assert all(isinstance(line, str) and line for line in lines)
    assert any('OLMON' in line for line in lines)


def test_render_has_no_ansi_when_colour_disabled():
    text = '\n'.join(render(_snapshot(), colour=False))
    assert '\x1b[' not in text


def test_render_emits_ansi_when_colour_enabled():
    text = '\n'.join(render(_snapshot(), colour=True))
    assert '\x1b[' in text


def test_render_includes_model_and_request():
    model = ModelInfo('llama3:8b', 'Q4_K_M', 4000000000, 4000000000,
                      '100% GPU / 0% CPU', 8192, 1000, 12.2, 'estimated',
                      '3h00m', 'Single-model context inferred')
    req = RequestInfo('s1', '1', '2', 'generating', 'live', 25.0, 20.0, 20.0,
                      25.0, 100, '1m00s', 5.0, 5.0, 5.0, 50, 10.0, 120,
                      '2s ago', 'Model attribution unknown', 1100, 8192, 13.4)
    text = '\n'.join(render(_snapshot(models=[model], requests=[req]),
                           width=100, colour=False))
    assert 'llama3:8b' in text
    assert 'Q4_K_M' in text
    assert 'Runner s1' in text
    assert 'CURRENT' in text
    assert 'REQUEST context' in text or 'Request context' in text


def test_render_shows_adaptive_context_scale():
    text = '\n'.join(render(_snapshot(), width=88, colour=False))
    assert 'Context scale: 40.0-45.0%' in text


def test_render_uses_full_range_when_no_scale():
    text = '\n'.join(render(_snapshot(context_scale=None), width=88, colour=False))
    assert 'Context scale: N/A' in text


def test_render_loch_hint_reflects_stale_after():
    unlimited = '\n'.join(render(_snapshot(), width=100, colour=False))
    assert 'LOCF: ON (unlimited)' in unlimited
    bounded = '\n'.join(render(_snapshot(), width=100, colour=False, stale_after=30.0))
    assert 'LOCF: ON (30s)' in bounded


def test_render_loch_toggle():
    on = '\n'.join(render(_snapshot(), width=100, colour=False, locf=True))
    off = '\n'.join(render(_snapshot(), width=100, colour=False, locf=False))
    assert 'LOCF: ON' in on
    assert 'LOCF: OFF' in off


def test_render_legend_toggle():
    with_legend = '\n'.join(render(_snapshot(), width=100, colour=False, show_legend=True))
    without = '\n'.join(render(_snapshot(), width=100, colour=False, show_legend=False))
    assert 'CHART LEGEND' in with_legend
    assert 'CHART LEGEND' not in without


def test_render_always_keeps_footer():
    lines = render(_snapshot(), width=88, colour=False)
    assert 'Q Quit' in lines[-1]
    assert 'Ctrl+C Exit' in lines[-1]


def test_render_offline_snapshot():
    snap = _snapshot(host=_host(online=False, activity='Ollama unavailable', role='red'))
    text = '\n'.join(render(snap, width=88, colour=False))
    assert 'OFFLINE' in text
    assert 'Ollama unavailable' in text


def test_render_narrow_terminal_still_produces_output():
    lines = render(_snapshot(), width=40, colour=False, unicode=False)
    assert lines
    assert 'Q Quit' in lines[-1]


def test_terminal_and_snapshot_preserve_history_quality():
    reading = ThroughputSample(10.0, 23.0, Quality.CARRIED_FORWARD,
                               80.0, Quality.RECONSTRUCTED,
                               12.5, Quality.CARRIED_FORWARD, 10_000)
    snapshot = _snapshot(history=[reading],
                         context_scale=ContextScale(0.0, 100.0, 12.5, True))
    lines = render(snapshot, width=100, unicode=False, colour=False,
                   locf=False, show_legend=False)
    assert any('Generation rate' in line and '?' in line for line in lines)
    assert any('Prefill rate' in line and 'r' in line.split()[2]
               and '80.0 t/s' in line for line in lines)
    assert any('Context usage' in line and '~12.50%' in line for line in lines)
    exported, = snapshot.to_dict()['history']
    assert exported['generation_quality'] == Quality.CARRIED_FORWARD
    assert exported['prefill'] == 80.0
    assert exported['prefill_quality'] == Quality.RECONSTRUCTED
    assert exported['context'] == 12.5
    assert exported['context_quality'] == Quality.CARRIED_FORWARD
