"""Tests for rendering GufoMon snapshots in the terminal dashboard.

These lock in the GufoMon presentation contract (identity-driven headings,
the aggregate workload row and the STATISTICS section) and confirm the
default OlMon rendering is byte-identical to before identity injection.
"""
from __future__ import annotations

from olmon.core.models import (
    HostInfo, ModelInfo, RequestInfo, ResourceReading, Snapshot,
    ThroughputSample)
from olmon.identity import GUFOMON_IDENTITY, OLMON_IDENTITY
from olmon.terminal.renderer import _capacity_text, _stat_text, render

BASE = 'http://127.0.0.1:8080'


def _gufo_snapshot(stats=None, requests=None, models=None):
    host = HostInfo('host', '12:00:00', BASE, 'Unknown', True, 'Generating',
                    'green', 5.0, 7, 'polling')
    return Snapshot(
        host=host,
        models=models if models is not None else [
            ModelInfo('qwen', 'N/A', None, None, None, 1048576, 524288, 50.0,
                      'calculated', 'N/A', 'Server configuration; not load state',
                      1048576, 1)],
        requests=requests if requests is not None else [
            RequestInfo('Aggregate', '', '', 'Generating', 'live', 12.5, 11.0,
                        9.0, 20.0, 5000, None, 300.0, 320.0, 350.0, 900,
                        3.0, None, '2s ago',
                        'Server aggregate; no per-request identity',
                        524288, 1048576, 50.0)],
        history=[ThroughputSample(float(i), 10.0, 'observed', None, 'unknown',
                                  42.0, 'calculated', int(i) * 1000)
                 for i in range(1, 6)],
        stats=stats if stats is not None else [
            ResourceReading('Requests in flight', 1.0,
                            'llamacpp:requests_processing', 'count'),
            ResourceReading('Mean time to first token', 0.25,
                            'cumulative since server start', 'seconds')])


def test_render_uses_gufomon_identity():
    text = '\n'.join(render(_gufo_snapshot(), width=100, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert 'GufoMon' in text
    assert 'Gufo Unknown' in text
    assert 'SERVED MODELS' in text
    assert '1 served' in text
    assert 'qwen' in text
    assert 'Poll: polling' in text
    assert 'Aggregate workload' in text
    # Gufo's average is a lifetime aggregate, not a per-request figure.
    assert 'LIFETIME AVG' in text
    assert 'REQUEST AVG' not in text
    # The context capacity basis note is shown (assert on one unbreakable
    # word because textwrap may split at hyphens).
    assert 'harness' in text


def test_render_olmon_keeps_request_average_label():
    snap = _gufo_snapshot()
    text = '\n'.join(render(snap, width=100, colour=False,
                            identity=OLMON_IDENTITY))
    assert 'REQUEST AVG' in text
    assert 'LIFETIME AVG' not in text


def test_render_shows_statistics_section():
    text = '\n'.join(render(_gufo_snapshot(), width=100, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert 'STATISTICS' in text
    assert 'Requests in flight: 1' in text
    assert 'Mean time to first token: 0.250s' in text


def test_render_without_stats_omits_section():
    text = '\n'.join(render(_gufo_snapshot(stats=[]), width=100, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert 'STATISTICS' not in text


def test_render_gufomon_idle_hint_and_empty_models():
    snap = _gufo_snapshot(requests=[], models=[])
    text = '\n'.join(render(snap, width=100, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert 'No model served' in text
    assert 'No inference activity reported by Gufo.' in text


def test_stat_text_formats_each_kind():
    assert _stat_text(ResourceReading('p', 12.34, '', 'percent')) == 'p: 12.3%'
    assert _stat_text(ResourceReading('c', 1234.0, '', 'count')) == 'c: 1,234'
    assert _stat_text(ResourceReading('s', 0.25, 'note', 'seconds')) == \
        's: 0.250s  note'
    assert _stat_text(ResourceReading('r', 12.34, '', 'rate')) == 'r: 12.3 t/s'
    assert _stat_text(ResourceReading('p', None, '', 'percent')) == 'p: N/A'
    assert _stat_text(ResourceReading('x', 'text', '', 'other')) == 'x: text'


def test_render_shows_advertised_and_runtime_capacity():
    text = '\n'.join(render(_gufo_snapshot(), width=120, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert '1,048,576 advertised' in text
    assert '1,048,576 runtime tokens (1 session)' in text


def test_render_used_percent_without_token_estimate():
    snap = _gufo_snapshot(models=[ModelInfo(
        'qwen', 'N/A', None, None, None, 1048576, None, 25.0,
        'calculated', 'N/A', 'Server configuration; not load state',
        200000, 1)])
    text = '\n'.join(render(snap, width=120, colour=False,
                            identity=GUFOMON_IDENTITY))
    assert '25.00% (tokens unknown)' in text


def test_capacity_text_formats_each_case():
    def model(advertised, runtime, sessions):
        return ModelInfo('qwen', 'N/A', None, None, None, advertised,
                         None, None, 'unknown', 'N/A', '',
                         context_capacity_runtime=runtime,
                         context_sessions=sessions)

    both = model(1048576, 1048576, 1)
    assert _capacity_text(both, GUFOMON_IDENTITY) == \
        '1,048,576 advertised | 1,048,576 runtime tokens (1 session)'
    plural = model(1048576, 200000, 3)
    assert _capacity_text(plural, GUFOMON_IDENTITY) == \
        '1,048,576 advertised | 200,000 runtime tokens (3 sessions)'
    unknown_runtime = model(1048576, None, None)
    assert _capacity_text(unknown_runtime, GUFOMON_IDENTITY) == \
        '1,048,576 advertised | runtime N/A'
    unknown_advertised = model(None, 200000, 1)
    assert _capacity_text(unknown_advertised, GUFOMON_IDENTITY) == \
        'N/A advertised | 200,000 runtime tokens (1 session)'
    # OlMon has no runtime label and keeps the single-value display.
    assert _capacity_text(both, OLMON_IDENTITY) == '1,048,576 tokens'
    assert _capacity_text(model(None, None, None), OLMON_IDENTITY) == 'N/A'


def test_olmon_default_rendering_is_unchanged():
    snap = _gufo_snapshot()
    default = render(snap, width=100, colour=False)
    explicit = render(snap, width=100, colour=False, identity=OLMON_IDENTITY)
    assert default == explicit
    text = '\n'.join(default)
    assert 'OlMon' in text
    assert 'LOADED MODELS' in text
    assert 'Runner Aggregate' in text
    assert 'STATISTICS' in text