"""Tests for the shared telemetry engine.

These exercise request tracking, quality classification, prefill
reconstruction, LOCF carry-forward and snapshot production without a live
Ollama service (the API, journal and resources are stubbed by conftest).
"""
from __future__ import annotations

import time

from olmon.core.models import Quality, ThroughputSample


def sample(ts: float, prefill=None, prefill_quality='unknown'):
    return ThroughputSample(ts, None, 'unknown', prefill, prefill_quality,
                            None, 'unknown', wall_ms=int(ts * 1000))


def _gen_event():
    return {
        'MESSAGE': ('llama server id 1 | task 2 n_gen = 100 , '
                    'tg = 20.5 t/s , tg_3s = 25.0'),
        '_STREAM_ID': 's1',
    }


def test_quality_classifiers_keep_states_distinct(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    assert eng._gen_quality(None, False) == Quality.UNKNOWN
    assert eng._gen_quality(0, False) == Quality.ZERO
    assert eng._gen_quality(5.0, False) == Quality.OBSERVED
    assert eng._gen_quality(5.0, True) == Quality.CARRIED_FORWARD
    assert eng._prefill_quality(None, False) == Quality.UNKNOWN
    assert eng._prefill_quality(0, True) == Quality.CARRIED_FORWARD
    assert eng._context_quality(None, False) == Quality.UNKNOWN
    assert eng._context_quality(12.0, True) == Quality.CARRIED_FORWARD


def test_event_tracks_generation_request(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.event(_gen_event())
    req = eng.requests[('s1', '1', '2')]
    assert req['state'] == 'generating'
    assert req['tokens'] == 100
    assert req['average'] == 20.5
    assert req['current'] == 25.0
    assert eng.peak == 25.0
    assert eng.last_activity is not None


def test_event_ignores_invalid_task(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.event({'MESSAGE': 'llama server id 1 | task -1 n_gen = 10 , tg = 1 t/s , tg_3s = 1',
               '_STREAM_ID': 's1'})
    assert eng.requests == {}


def test_event_loading_marks_loading_window(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    before = time.monotonic()
    eng.event({'MESSAGE': 'loading model', '_STREAM_ID': 's1'})
    assert eng.loading_until >= before + 29


def test_chart_rates_offline(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    decode, prefill, dh, ph = eng.chart_rates(time.monotonic(),
                                              available=False, loaded=False, journal_ok=True)
    assert (decode, prefill, dh, ph) == (None, None, False, False)


def test_chart_rates_journal_down(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    decode, prefill, dh, ph = eng.chart_rates(time.monotonic(),
                                              available=True, loaded=True, journal_ok=False)
    assert (decode, prefill, dh, ph) == (None, None, False, False)


def test_chart_rates_idle_when_no_model(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    decode, prefill, dh, ph = eng.chart_rates(time.monotonic(),
                                              available=True, loaded=False, journal_ok=True)
    assert decode == 0.0
    assert prefill == 0.0


def test_chart_rates_reports_generation(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.event(_gen_event())
    decode, prefill, decode_held, prefill_held = eng.chart_rates(
        time.monotonic(), available=True, loaded=True, journal_ok=True)
    assert decode == 25.0


def test_reconstruct_prefill_backfills_unknowns_only(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.history.append(sample(1.0))                      # unknown -> backfilled
    eng.history.append(sample(2.0))                      # unknown -> backfilled
    eng.history.append(sample(3.0))                      # unknown -> backfilled
    eng.history.append(sample(4.0, prefill=100.0,       # observed -> preserved
                             prefill_quality=Quality.OBSERVED))
    eng.prefill_windows = [(1.0, 4.0, 55.0)]
    eng.reconstruct_prefill()

    items = eng.history.items()
    for s in items[:3]:
        assert s.prefill == 55.0
        assert s.prefill_quality == Quality.RECONSTRUCTED
    assert items[3].prefill == 100.0
    assert items[3].prefill_quality == Quality.OBSERVED
    assert eng.prefill_windows == []


def test_carry_prefill_extends_across_unknowns(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.history.append(sample(1.0, prefill=50.0, prefill_quality=Quality.OBSERVED))
    eng.history.append(sample(2.0))
    eng.history.append(sample(3.0))
    eng.carry_reconstructed_prefill()

    items = eng.history.items()
    assert items[1].prefill == 50.0
    assert items[1].prefill_quality == Quality.CARRIED_FORWARD
    assert items[2].prefill == 50.0
    assert items[2].prefill_quality == Quality.CARRIED_FORWARD


def test_carry_prefill_stops_at_known_zero(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.history.append(sample(1.0, prefill=50.0, prefill_quality=Quality.OBSERVED))
    eng.history.append(sample(2.0, prefill=0.0, prefill_quality=Quality.ZERO))
    eng.history.append(sample(3.0))
    eng.carry_reconstructed_prefill()

    items = eng.history.items()
    assert items[1].prefill == 0.0  # known zero preserved
    assert items[2].prefill is None  # carry must not cross the barrier


def test_snapshot_offline(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    snap = eng.snapshot(1)
    assert snap.host.online is False
    assert snap.host.activity == 'Ollama unavailable'
    assert snap.host.activity_role == 'red'
    assert len(snap.history) == 1
    assert snap.to_dict()['host']['online'] is False


def test_snapshot_online_model(online_engine):
    eng = online_engine(base='http://127.0.0.1:11434', interval=5.0)
    snap = eng.snapshot(1)
    assert snap.host.online is True
    assert snap.host.version == '0.34.2'
    assert len(snap.models) == 1
    model = snap.models[0]
    assert model.name == 'llama3:8b'
    assert model.allocation == '100% GPU / 0% CPU'
    assert model.context_length == 8192


def test_reset_clears_accumulated_state(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0)
    eng.event(_gen_event())
    eng.snapshot(1)
    eng.peak = 99.0
    eng.reset()
    assert eng.requests == {}
    assert len(eng.history) == 0
    assert eng.peak is None
    assert eng.prefill_windows == []
    assert eng.prefill_pending == []


def test_retention_expands_history_capacity(offline_engine):
    eng = offline_engine(base='http://127.0.0.1:11434', interval=5.0,
                         retention_seconds=3600)
    # max(60, 3600 / 5) = 720 samples.
    assert eng.history.capacity == 720
