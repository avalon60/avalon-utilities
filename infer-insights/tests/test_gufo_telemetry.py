"""Tests for the read-only Gufo telemetry engine.

The engine is exercised against a stubbed Gufo HTTP surface and a
controllable clock. The tests lock in the telemetry-integrity contract:
counter-delta rates, restart discard, honest unknown/zero quality,
never-carried-forward context, omitted-when-absent statistics and the
aggregate workload row.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import olmon.core.gufo_telemetry as gt
import olmon.core.models as models
from olmon.core.models import Quality
from olmon.core.prometheus import parse_prometheus

BASE = 'http://127.0.0.1:8080'


def metrics(gen=None, prompt=None, cached=None, processing=None, deferred=None,
            kv=None, n_max=None, decode_seconds=None, prompt_seconds=None,
            reported_gen=None, reported_prefill=None, completed=None,
            preemptions=None, device_lost=None, spec_draft=None,
            spec_accepted=None, lookup=None, lookup_ok=None, prefix_q=None,
            prefix_h=None, ttft=None, queue=None, e2e=None, tpot=None,
            slots=None):
    """Build a Prometheus scrape body from optional Gufo metric values."""
    lines = []

    def put(name, value):
        if value is not None:
            lines.append(f'{name} {value}')

    put('llamacpp:tokens_predicted_total', gen)
    put('llamacpp:prompt_tokens_total', prompt)
    put('llamacpp:prompt_tokens_cached_total', cached)
    put('llamacpp:requests_processing', processing)
    put('llamacpp:requests_deferred', deferred)
    put('llamacpp:kv_cache_usage_ratio', kv)
    put('llamacpp:n_tokens_max', n_max)
    put('llamacpp:tokens_predicted_seconds_total', decode_seconds)
    put('llamacpp:prompt_seconds_total', prompt_seconds)
    put('llamacpp:predicted_tokens_seconds', reported_gen)
    put('llamacpp:prompt_tokens_seconds', reported_prefill)
    for reason, value in (completed or {}).items():
        lines.append(f'gufo_request_success_total{{finished_reason="{reason}"}} {value}')
    put('gufo_request_preemptions_total', preemptions)
    put('gufo_device_lost_total', device_lost)
    put('llamacpp:spec_decode_num_draft_tokens_total', spec_draft)
    put('llamacpp:spec_decode_num_accepted_tokens_total', spec_accepted)
    put('gufo_spec_lookup_tokens_total', lookup)
    put('gufo_spec_lookup_accepted_tokens_total', lookup_ok)
    put('gufo_prefix_cache_queries_total', prefix_q)
    put('gufo_prefix_cache_hits_total', prefix_h)
    for name, mean in (('gufo_time_to_first_token_seconds', ttft),
                       ('gufo_request_queue_seconds', queue),
                       ('gufo_e2e_request_latency_seconds', e2e),
                       ('gufo_time_per_output_token_seconds', tpot)):
        if mean is not None:
            lines.append(f'{name}_sum {mean * 10}')
            lines.append(f'{name}_count 10')
    for slot, value in (slots or {}).items():
        lines.append(f'gufo_slot_generated_tokens_total{{slot="{slot}"}} {value}')
    return '\n'.join(lines)


@pytest.fixture
def harness(monkeypatch):
    """A stubbed Gufo surface with a controllable clock.

    Returns:
        A namespace with ``clock`` (advanceable), ``state`` (mutable stub
        responses) and ``engine`` (a factory for the engine under test).
    """
    class Clock:
        now = 1000.0

        def monotonic(self):
            return self.now

        def time(self):
            return self.now

        def advance(self, seconds):
            self.now += seconds

    clock = Clock()
    monkeypatch.setattr(gt, 'time', clock)

    class StubResources:
        def read_all(self):
            return ([models.ResourceReading('CPU', 12.5, '', 'cpu')], False)

    monkeypatch.setattr(gt, 'ResourceCollector', StubResources)

    state = {'metrics': '', 'models': [], 'metrics_ok': True,
             'models_ok': True, 'healthy': True, 'props': None,
             'props_ok': True, 'calls': 0}

    def get_metrics(base):
        state['calls'] += 1
        if not state['metrics_ok']:
            return {}, False
        return parse_prometheus(state['metrics']), True

    def get_models(base):
        state['calls'] += 1
        if not state['models_ok']:
            return [], False
        return state['models'], True

    def get_props(base):
        state['calls'] += 1
        if not state['props_ok']:
            return None, False
        return state['props'], True

    def get_health(base):
        state['calls'] += 1
        return state['healthy'], 'ok' if state['healthy'] else ''

    monkeypatch.setattr(gt, 'get_metrics', get_metrics)
    monkeypatch.setattr(gt, 'get_models', get_models)
    monkeypatch.setattr(gt, 'get_props', get_props)
    monkeypatch.setattr(gt, 'get_health', get_health)
    return SimpleNamespace(
        clock=clock, state=state,
        engine=lambda **kw: gt.GufoTelemetryEngine(BASE, 5.0, **kw))


QWEN = [{'id': 'qwen', 'context_length': 8192}]
QWEN_1M = [{'id': 'qwen', 'context_length': 1048576}]


def props(n_ctx=8192, total_slots=1):
    """Build a ``/props`` body with the given runtime context and slots."""
    return {'total_slots': total_slots,
            'default_generation_settings': {'n_ctx': n_ctx}}


def test_first_cycle_rates_are_unknown_not_zero(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0)
    harness.state['models'] = QWEN
    engine = harness.engine()
    snap = engine.snapshot(1)
    assert snap.requests[0].current is None
    sample = snap.history[-1]
    assert sample.generation is None
    assert sample.generation_quality == Quality.UNKNOWN
    assert sample.generation_quality != Quality.ZERO
    assert snap.host.journal_status == 'polling'


def test_second_cycle_measures_counter_delta_rate(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0)
    engine = harness.engine()
    engine.snapshot(1)
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=50, processing=1, prompt=100,
                                       decode_seconds=25)
    snap = engine.snapshot(2)
    sample = snap.history[-1]
    assert sample.generation == pytest.approx(10.0)
    assert sample.generation_quality == Quality.OBSERVED
    assert snap.requests[0].rolling == pytest.approx(10.0)
    assert snap.requests[0].current == pytest.approx(10.0)
    assert snap.requests[0].average == pytest.approx(2.0)
    assert engine.peak == pytest.approx(10.0)
    assert snap.host.activity == 'Generating'
    assert snap.host.activity_role == 'green'


def test_no_movement_within_interval_is_confirmed_zero(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0)
    engine = harness.engine()
    engine.snapshot(1)
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=0, processing=0)
    snap = engine.snapshot(2)
    sample = snap.history[-1]
    assert sample.generation == 0.0
    assert sample.generation_quality == Quality.ZERO
    assert snap.host.activity == 'Idle'


def test_restart_discards_deltas_and_rebaselines(harness):
    harness.state['metrics'] = metrics(gen=100, processing=1)
    engine = harness.engine()
    engine.snapshot(1)
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=150, processing=1)
    engine.snapshot(2)
    harness.clock.advance(5)
    # The counter fell: a restart, never a negative rate.
    harness.state['metrics'] = metrics(gen=10, processing=0)
    snap = engine.snapshot(3)
    sample = snap.history[-1]
    assert sample.generation is None
    assert sample.generation_quality == Quality.UNKNOWN
    assert snap.requests[0].rolling is None
    # The next cycle measures against the new baseline.
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=60, processing=1)
    snap = engine.snapshot(4)
    assert snap.history[-1].generation == pytest.approx(10.0)


def test_failed_poll_carries_forward_within_stale_after(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0)
    engine = harness.engine(stale_after=30.0)
    engine.snapshot(1)
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=100, processing=1)
    engine.snapshot(2)
    harness.clock.advance(5)
    harness.state['metrics_ok'] = False
    snap = engine.snapshot(3)
    sample = snap.history[-1]
    assert sample.generation == pytest.approx(20.0)
    assert sample.generation_quality == Quality.CARRIED_FORWARD
    assert snap.requests[0].label == 'stale'
    assert snap.host.journal_status == 'poll error'
    # Beyond the hold age the carry is dropped, not extended.
    harness.clock.advance(31)
    snap = engine.snapshot(4)
    assert snap.history[-1].generation is None
    assert snap.history[-1].generation_quality == Quality.UNKNOWN


def test_failed_poll_never_carries_context_forward(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5)
    harness.state['models'] = QWEN
    engine = harness.engine()
    engine.snapshot(1)
    harness.clock.advance(5)
    harness.state['metrics_ok'] = False
    snap = engine.snapshot(2)
    sample = snap.history[-1]
    assert sample.context is None
    assert sample.context_quality == Quality.UNKNOWN


def test_context_is_calculated_clamped_and_scaled_by_sessions(harness):
    harness.state['models'] = QWEN
    harness.state['props'] = props()
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.context_percent == pytest.approx(50.0)
    assert model.context_used == 4096
    assert snap.history[-1].context_quality == Quality.CALCULATED
    assert snap.context_scale is not None
    assert snap.context_scale.latest_stale is False
    # Sessions come from /props total_slots, not the per-slot counters;
    # the runtime capacity scales with them.
    harness.clock.advance(5)
    harness.state['props'] = props(total_slots=3)
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5,
                                       slots={'slot0': 5, 'slot1': 7})
    snap = engine.snapshot(2)
    assert snap.models[0].context_used == 12288
    assert snap.requests[0].context_capacity == 24576
    # Out-of-range ratios clamp without fabricating occupancy.
    harness.clock.advance(5)
    harness.state['props'] = props()
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=1.5)
    snap = engine.snapshot(3)
    assert snap.models[0].context_percent == 100.0
    assert snap.models[0].context_used == 8192
    # Without a ratio the context stays unknown despite known capacity.
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=0, processing=0)
    snap = engine.snapshot(4)
    assert snap.models[0].context_percent is None
    assert snap.models[0].context_quality == 'unknown'


def test_runtime_capacity_differs_from_advertised(harness):
    """Token maths uses the runtime capacity, never the advertised one."""
    harness.state['models'] = QWEN_1M
    harness.state['props'] = props(n_ctx=200000)
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.25)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.context_length == 1048576
    assert model.context_capacity_runtime == 200000
    assert model.context_sessions == 1
    assert model.context_percent == pytest.approx(25.0)
    assert model.context_used == 50000
    assert snap.requests[0].context_capacity == 200000
    assert snap.requests[0].context_used == 50000


@pytest.mark.parametrize(('runtime', 'occupied', 'percent'), [
    (200000, 0, 0.0),
    (200000, 50000, 25.0),
    (200000, 100000, 50.0),
    (200000, 150000, 75.0),
    (200000, 180000, 90.0),
    (200000, 200000, 100.0),
    # A non-round capacity proves the maths uses the exact configured
    # runtime value rather than a hard-coded 200K assumption.
    (153600, 38400, 25.0),
    (153600, 76800, 50.0),
])
def test_utilisation_acceptance_table(harness, runtime, occupied, percent):
    harness.state['models'] = [{'id': 'qwen', 'context_length': runtime * 4}]
    harness.state['props'] = props(n_ctx=runtime)
    harness.state['metrics'] = metrics(gen=0, processing=0,
                                       kv=occupied / runtime)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.context_capacity_runtime == runtime
    assert model.context_percent == pytest.approx(percent)
    assert model.context_used == occupied
    assert snap.history[-1].context == pytest.approx(percent)


def test_runtime_capacity_unavailable_keeps_percent_and_drops_tokens(harness):
    harness.state['models'] = QWEN_1M
    harness.state['props_ok'] = False
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.context_length == 1048576
    assert model.context_capacity_runtime is None
    assert model.context_sessions is None
    # The server normalises the ratio by its own effective context, so the
    # percentage survives without any capacity input.
    assert model.context_percent == pytest.approx(50.0)
    assert model.context_quality == 'calculated'
    # The token estimate stays unknown; the advertised value is not
    # silently substituted for the runtime capacity.
    assert model.context_used is None
    assert snap.requests[0].context_used is None
    assert snap.requests[0].context_capacity is None
    assert snap.requests[0].context_percent == pytest.approx(50.0)
    assert snap.history[-1].context == pytest.approx(50.0)


@pytest.mark.parametrize(('bad_props', 'runtime', 'sessions'), [
    ({'total_slots': 1}, None, 1),
    ({'default_generation_settings': {'n_ctx': 0}, 'total_slots': 1}, None, 1),
    ({'default_generation_settings': {'n_ctx': -5}, 'total_slots': 1}, None, 1),
    ({'default_generation_settings': {'n_ctx': 'big'}, 'total_slots': 1},
     None, 1),
    ({'default_generation_settings': 7, 'total_slots': 1}, None, 1),
    ({'total_slots': 0, 'default_generation_settings': {'n_ctx': 200000}},
     200000, None),
    ({'total_slots': 'one', 'default_generation_settings': {'n_ctx': 200000}},
     200000, None),
])
def test_malformed_props_yield_unknown_runtime_values(harness, bad_props,
                                                      runtime, sessions):
    harness.state['models'] = QWEN
    harness.state['props'] = bad_props
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.context_capacity_runtime == runtime
    assert model.context_sessions == sessions
    # A missing half of the runtime pair suppresses the token estimate;
    # the percentage, which needs no capacity, still stands.
    assert model.context_percent == pytest.approx(50.0)
    assert model.context_used is None
    assert snap.requests[0].context_capacity is None


def test_session_count_comes_from_props_not_slot_counters(harness):
    harness.state['models'] = QWEN
    harness.state['props'] = props(n_ctx=8192, total_slots=4)
    # Only one slot counter is visible; the configured count still rules.
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.25,
                                       slots={'slot0': 10})
    engine = harness.engine()
    snap = engine.snapshot(1)
    assert snap.models[0].context_sessions == 4
    assert snap.models[0].context_used == 8192
    assert snap.requests[0].context_capacity == 32768


def test_capacity_and_model_changes_never_rewrite_history(harness):
    """Samples store percentages only, so a later capacity change, model
    change or restart cannot retroactively alter historical samples."""
    harness.state['models'] = QWEN_1M
    harness.state['props'] = props(n_ctx=200000)
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.5)
    engine = harness.engine()
    engine.snapshot(1)
    assert engine.history.items()[0].context == pytest.approx(50.0)
    # Capacity changes (e.g. a restart with a different context).
    harness.clock.advance(5)
    harness.state['props'] = props(n_ctx=400000)
    harness.state['metrics'] = metrics(gen=100, processing=1, kv=0.25)
    snap = engine.snapshot(2)
    assert snap.history[-1].context == pytest.approx(25.0)
    assert engine.history.items()[0].context == pytest.approx(50.0)
    assert engine.history.items()[0].context_quality == Quality.CALCULATED
    # A model change likewise affects only later samples.
    harness.clock.advance(5)
    harness.state['models'] = [{'id': 'other', 'context_length': 32768}]
    harness.state['props'] = props(n_ctx=32768)
    harness.state['metrics'] = metrics(gen=200, processing=1, kv=0.5)
    snap = engine.snapshot(3)
    assert snap.models[0].name == 'other'
    assert snap.models[0].context_capacity_runtime == 32768
    assert snap.history[-1].context == pytest.approx(50.0)
    assert engine.history.items()[0].context == pytest.approx(50.0)
    assert engine.history.items()[1].context == pytest.approx(25.0)


def test_model_dict_carries_runtime_capacity_fields(harness):
    harness.state['models'] = QWEN_1M
    harness.state['props'] = props(n_ctx=200000, total_slots=2)
    harness.state['metrics'] = metrics(gen=0, processing=0, kv=0.25)
    engine = harness.engine()
    entry = engine.snapshot(1).to_dict()['models'][0]
    assert entry['context_length'] == 1048576
    assert entry['context_capacity_runtime'] == 200000
    assert entry['context_sessions'] == 2
    assert entry['context_used'] == 100000
    assert entry['context_percent'] == pytest.approx(25.0)


def test_activity_state_classification():
    classify = gt.GufoTelemetryEngine._activity
    assert classify(False, 0, 0, None, None) == 'Gufo unavailable'
    assert classify(True, 2, 0, 10.0, 0.0) == 'Generating'
    assert classify(True, 2, 0, 0.0, 5.0) == 'Processing prompt'
    assert classify(True, 2, 0, None, None) == 'Activity unknown'
    assert classify(True, 0, 3, 0.0, 0.0) == 'Queued (3 deferred)'
    assert classify(True, 0, 0, 0.0, 0.0) == 'Idle'
    assert classify(True, None, None, None, None) == 'Activity unknown'
    role = gt.GufoTelemetryEngine._activity_role
    assert role('Generating', True) == 'green'
    assert role('Gufo unavailable', False) == 'red'
    assert role('Queued (3 deferred)', True) == 'amber'
    assert role('Activity unknown', True) == 'amber'
    assert role('Idle', True) == 'blue'


def test_model_info_reports_configuration_not_load_state(harness):
    harness.state['models'] = QWEN
    harness.state['metrics'] = metrics(gen=0, processing=0)
    engine = harness.engine()
    snap = engine.snapshot(1)
    model = snap.models[0]
    assert model.name == 'qwen'
    assert model.quantization == 'N/A'
    assert model.size is None
    assert model.keep_alive == 'N/A'
    assert model.context_length == 8192
    assert model.attribution == 'Server configuration; not load state'


def test_unreachable_snapshot_reports_offline_with_no_workload(harness):
    harness.state['metrics_ok'] = False
    harness.state['models_ok'] = False
    harness.state['props_ok'] = False
    harness.state['healthy'] = False
    engine = harness.engine()
    snap = engine.snapshot(1)
    assert snap.host.online is False
    assert snap.host.activity == 'Gufo unavailable'
    assert snap.host.activity_role == 'red'
    assert snap.host.journal_status == 'unreachable'
    assert snap.requests == []
    assert snap.stats == []


def test_partial_reachability_marks_poll_error(harness):
    harness.state['models'] = QWEN
    harness.state['metrics_ok'] = False
    engine = harness.engine()
    snap = engine.snapshot(1)
    assert snap.host.online is True
    assert snap.host.journal_status == 'poll error'
    assert snap.host.activity == 'Activity unknown'
    assert len(snap.requests) == 1
    assert snap.requests[0].label == 'stale'
    assert snap.requests[0].current is None


def test_workload_row_is_aggregate_without_per_request_identity(harness):
    harness.state['models'] = QWEN
    harness.state['metrics'] = metrics(gen=0, processing=1)
    engine = harness.engine()
    snap = engine.snapshot(1)
    req = snap.requests[0]
    assert req.runner == 'Aggregate'
    assert req.slot == ''
    assert req.task == ''
    assert req.attribution == 'Server aggregate; no per-request identity'
    assert req.label == 'live'


def test_stats_rows_omit_absent_metrics(harness):
    harness.state['metrics'] = metrics(processing=2, deferred=1)
    engine = harness.engine()
    snap = engine.snapshot(1)
    labels = [row.label for row in snap.stats]
    assert labels == ['Requests in flight', 'Requests deferred']


def test_stats_rows_cover_full_metric_surface(harness):
    harness.state['metrics'] = metrics(
        gen=0, processing=0, completed={'stop': 8, 'length': 2},
        preemptions=1, device_lost=0, spec_draft=200, spec_accepted=100,
        lookup=50, lookup_ok=25, prefix_q=40, prefix_h=10,
        ttft=0.25, queue=0.05, e2e=3.5, tpot=0.02,
        n_max=2048, reported_gen=12.5, reported_prefill=300.0,
        slots={'slot0': 1234})
    engine = harness.engine()
    snap = engine.snapshot(1)
    rows = {row.label: row for row in snap.stats}
    assert rows['Completed requests'].value == 10.0
    assert rows['Preemptions'].value == 1.0
    assert rows['Spec decode acceptance'].value == pytest.approx(50.0)
    assert rows['Prompt-lookup acceptance'].value == pytest.approx(50.0)
    assert rows['Prefix-cache hit rate'].value == pytest.approx(25.0)
    assert rows['Mean time to first token'].value == pytest.approx(0.25)
    assert rows['Mean time to first token'].detail == 'cumulative since server start'
    assert rows['Mean end-to-end latency'].value == pytest.approx(3.5)
    assert rows['Lifetime max in-flight tokens'].value == 2048.0
    assert rows['Reported generation'].value == 12.5
    assert 'updates between requests' in rows['Reported generation'].detail
    assert rows['Session slot0 generated'].value == 1234.0


def test_spec_since_reset_appears_only_after_counter_movement(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0,
                                       spec_draft=200, spec_accepted=100)
    engine = harness.engine()
    first = engine.snapshot(1)
    assert 'Spec acceptance (since reset)' not in [r.label for r in first.stats]
    harness.clock.advance(5)
    harness.state['metrics'] = metrics(gen=0, processing=0,
                                       spec_draft=210, spec_accepted=105)
    snap = engine.snapshot(2)
    rows = {row.label: row for row in snap.stats}
    assert rows['Spec acceptance (since reset)'].value == pytest.approx(50.0)


def test_snapshot_serialisation_includes_stats(harness):
    harness.state['metrics'] = metrics(processing=2, kv=0.25)
    harness.state['models'] = QWEN
    engine = harness.engine()
    body = engine.snapshot(1).to_dict()
    assert isinstance(body['stats'], list)
    assert body['stats'][0] == {'label': 'Requests in flight', 'value': 2.0,
                                'detail': 'llamacpp:requests_processing',
                                'kind': 'count'}


def test_reset_clears_state_without_touching_the_server(harness):
    harness.state['metrics'] = metrics(gen=0, processing=0)
    harness.state['models'] = QWEN
    engine = harness.engine()
    engine.snapshot(1)
    harness.state['metrics_ok'] = False
    harness.state['models_ok'] = False
    harness.state['healthy'] = False
    engine.reset()
    assert engine.history.items() == []
    assert engine.peak is None
    assert engine.prefill_peak is None
    assert engine._baselines == {}
    assert not engine._gen_window
    # Reset made no further API calls: the stub counters are unchanged.
    calls_before = harness.state['calls']
    engine.reset()
    assert harness.state['calls'] == calls_before


def test_close_is_a_noop_kept_for_parity(harness):
    harness.engine().close()