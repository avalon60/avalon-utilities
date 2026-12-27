"""Exercise journal source clocks independently from snapshot drain time."""
# Author: Clive Bostock
# Date: 23-Dec-2026
# Description: Verify event-time attribution through journal ingestion.
import pytest

from olmon.core.models import Quality


def test_between_poll_prefill_and_delayed_correction(online_engine, monkeypatch):
    """A completed operation between polls corrects the ending interval."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    clock[0] = 105
    engine.snapshot(2)

    def record(stamp, message):
        return {'MESSAGE': 'id 1 | task 2 ' + message,
                '_STREAM_ID': 'runner', '_SYSTEMD_INVOCATION_ID': 'service',
                '_BOOT_ID': engine.boot_id,
                '__MONOTONIC_TIMESTAMP': str(int(stamp * 1e6))}

    engine.journal._records = [
        record(103, 'stop processing'),
        record(101, 'processing task'),
        record(101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        record(103, 'prompt eval time = 2000 ms / 100 tokens (20 ms per token, 50 tokens per second)'),
    ]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[1].prefill == 50
    assert snapshot.history[1].prefill_quality == Quality.RECONSTRUCTED
    assert snapshot.history[2].prefill == 0
    assert snapshot.history[2].prefill_quality == Quality.ZERO


def test_unvalidated_clock_cannot_create_observation(offline_engine):
    """Missing and foreign boot clocks leave telemetry unknown."""
    engine = offline_engine('http://localhost', 5)
    engine.event({'MESSAGE': 'id 1 | task 2 processing task',
                  '_STREAM_ID': 'runner'})
    assert engine.requests == {}


def _record(engine, stamp, message, task=2, stream='runner'):
    """Build source-clock evidence for an independently identified request."""
    return {'MESSAGE': f'id 1 | task {task} ' + message,
            '_STREAM_ID': stream, '_SYSTEMD_INVOCATION_ID': 'service',
            '_BOOT_ID': engine.boot_id,
            '__MONOTONIC_TIMESTAMP': str(int(stamp * 1e6))}


def test_live_counter_rates_and_context_use_source_time(online_engine, monkeypatch):
    """A single drain keeps counter elapsed time and source freshness."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'processing task'),
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 102, 'prompt processing progress n_tokens = 100 n_past = 10'),
        _record(engine, 104, 'prompt processing progress n_tokens = 100 n_past = 50'),
    ]
    clock[0] = 105
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].prefill == 20
    assert snapshot.history[-1].prefill_quality == Quality.OBSERVED
    assert snapshot.history[-1].context == 50 / 8192 * 100
    clock[0] = 125
    snapshot = engine.snapshot(3)
    assert snapshot.history[-1].prefill is None
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD


def test_delayed_generation_never_refreshes_completed_operation(online_engine, monkeypatch):
    """Reordered delivery updates past evidence without reopening completion."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [_record(engine, 101, 'processing task'),
                               _record(engine, 104, 'stop processing')]
    clock[0] = 105
    engine.snapshot(2)
    engine.journal._records = [_record(engine, 103, 'n_gen = 20 , tg = 10 t/s , tg_3s = 12')]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[-1].generation == 0
    assert snapshot.history[-1].context is None
    assert engine.requests[('runner', '1', '2')]['state'] == 'complete'


def test_foreign_boot_and_future_timestamp_rejected(offline_engine, monkeypatch):
    """Only local validated source times can change request state."""
    import olmon.core.telemetry as telemetry
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 100)
    engine = offline_engine('http://localhost', 5)
    foreign = _record(engine, 90, 'processing task')
    foreign['_BOOT_ID'] = 'different-boot'
    engine.event(foreign)
    engine.event(_record(engine, 101, 'processing task'))
    assert not engine.requests
    assert not engine.evidence


def test_overlapping_operations_suppress_reconstruction(online_engine, monkeypatch):
    """Overlapping eligible source operations cannot claim one interval."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    for task in (2, 3):
        engine.journal._records.extend([
            _record(engine, 101, 'processing task', task),
            _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100', task),
            _record(engine, 103, 'prompt eval time = 2000 ms / 100 tokens (20 ms per token, 50 tokens per second)', task),
            _record(engine, 104, 'stop processing', task),
        ])
    clock[0] = 105
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].prefill_quality != Quality.RECONSTRUCTED


def test_context_correction_survives_quiet_tick_and_reset(online_engine, monkeypatch):
    """Retained estimates keep provenance until a replacement operation."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    clock[0] = 105
    engine.snapshot(2)
    engine.journal._records = [
        _record(engine, 101, 'processing task'),
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 103, 'prompt processing progress n_tokens = 100 n_past = 50'),
    ]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    corrected = snapshot.history[1].context
    assert corrected == 50 / 8192 * 100
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD
    clock[0] = 115
    snapshot = engine.snapshot(4)
    assert snapshot.history[1].context == corrected
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD
    engine.journal._records = [_record(engine, 116, 'processing task')]
    clock[0] = 120
    snapshot = engine.snapshot(5)
    assert snapshot.history[-1].context is None


def test_reused_identity_summary_is_unknown(online_engine, monkeypatch):
    """A summary cannot safely identify a reused operation identity."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'processing task'),
        _record(engine, 102, 'stop processing'),
        _record(engine, 103, 'processing task'),
        _record(engine, 103, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 105, 'prompt eval time = 2000 ms / 100 tokens (20 ms per token, 50 tokens per second)'),
    ]
    clock[0] = 106
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].prefill is None
    assert snapshot.history[-1].context is None


@pytest.mark.parametrize('cadence', [1, 5, 13])
def test_completed_prefill_inside_poll_interval(online_engine, monkeypatch, cadence):
    """Interval occupancy never scales down the active-phase source rate."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', cadence)
    engine.snapshot(1)
    start = 100 + cadence / 4
    elapsed = cadence / 4
    engine.journal._records = [
        _record(engine, start, 'processing task'),
        _record(engine, start, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, start + elapsed,
                f'prompt eval time = {elapsed * 1000} ms / 100 tokens (20 ms per token, 50 tokens per second)'),
        _record(engine, start + elapsed + cadence / 8, 'stop processing'),
    ]
    clock[0] = 100 + cadence
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].prefill == 50
    assert snapshot.history[-1].prefill_quality == Quality.RECONSTRUCTED


def test_generation_counter_reset_does_not_make_negative_rolling_rate(online_engine, monkeypatch):
    """A reset breaks the delta series and invalidates context continuity."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'processing task'),
        _record(engine, 102, 'n_gen = 100 , tg = 10 t/s , tg_3s = 12'),
        _record(engine, 104, 'n_gen = 2 , tg = 10 t/s , tg_3s = 12'),
    ]
    clock[0] = 105
    snapshot = engine.snapshot(2)
    assert snapshot.requests[0].rolling is None
    assert snapshot.history[-1].context is None


@pytest.mark.parametrize('late_record', [False, True])
def test_model_replacement_boundary_survives_history_replay(
        online_engine, monkeypatch, late_record):
    """A same-capacity replacement cannot borrow the earlier model's context."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    original_models = telemetry.get_models('http://localhost')[0]
    selected = [original_models[0]]
    monkeypatch.setattr(telemetry, 'get_models', lambda _: (selected, True))
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 103, 'prompt processing progress n_tokens = 100 n_past = 50'),
    ]
    clock[0] = 105
    assert engine.snapshot(2).history[-1].context == 50 / 8192 * 100
    selected[0] = dict(original_models[0], name='replacement', digest='other-model')
    clock[0] = 110
    assert engine.snapshot(3).history[-1].context is None
    # An old operation remains incompatible even when its source updates after
    # the model boundary. A late record also forces the historical replay path.
    engine.journal._records = [_record(engine, 111, 'n_gen = 10 , tg = 10 t/s , tg_3s = 12')]
    clock[0] = 115
    assert engine.snapshot(4).history[-1].context is None
    if late_record:
        engine.journal._records = [_record(engine, 104, 'prompt processing progress n_tokens = 100 n_past = 60')]
    clock[0] = 120
    snapshot = engine.snapshot(5)
    assert snapshot.history[2].context is None
    assert snapshot.history[3].context is None
    assert snapshot.history[-1].context is None


def test_new_prompt_alone_resets_every_operation_counter(online_engine, monkeypatch):
    """An omitted processing-task message cannot join two prompt operations."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 2)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 102, 'prompt processing progress n_tokens = 100 n_past = 10'),
        _record(engine, 104, 'prompt processing progress n_tokens = 100 n_past = 50'),
        _record(engine, 105, 'n_gen = 10 , tg = 10 t/s , tg_3s = 12'),
    ]
    clock[0] = 106
    engine.snapshot(2)
    engine.journal._records = [
        _record(engine, 107, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 80'),
        _record(engine, 108, 'prompt processing, n_tokens = 20, progress = 0.25, t = 1 s / 20 tokens per second'),
    ]
    clock[0] = 109
    snapshot = engine.snapshot(3)
    request = engine.requests[('runner', '1', '2')]
    assert request['start'] == 107
    assert request['samples'] == []
    assert 'tokens' not in request and 'current' not in request
    assert 'prefill_live' not in request and 'prefill_last' not in request
    assert snapshot.history[-1].prefill is None
    engine.journal._records = [
        _record(engine, 110, 'prompt processing progress n_tokens = 80 n_past = 40'),
        _record(engine, 111, 'eval time = 100 ms / 1000 tokens (20 ms per token, 50 tokens per second)'),
    ]
    clock[0] = 112
    snapshot = engine.snapshot(4)
    request = engine.requests[('runner', '1', '2')]
    assert snapshot.history[-1].prefill is None
    assert 'tokens' not in request and 'summary_tokens' not in request
    assert request['samples'] == []
    assert snapshot.history[-1].context == 40 / 8192 * 100


def test_context_freshness_belongs_to_selected_request(online_engine, monkeypatch):
    """A smaller fresh request cannot refresh the larger retained estimate."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 103, 'prompt processing progress n_tokens = 100 n_past = 100'),
    ]
    clock[0] = 105
    engine.snapshot(2)
    engine.journal._records = [
        _record(engine, 106, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 50', task=3),
        _record(engine, 108, 'prompt processing progress n_tokens = 50 n_past = 30', task=3),
    ]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[-1].context == 100 / 8192 * 100
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD


def test_completed_generation_is_not_added_to_current_request(online_engine, monkeypatch):
    """Sequential finished work does not inflate another request's rate."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'processing task'),
        _record(engine, 102, 'n_gen = 10 , tg = 10 t/s , tg_3s = 12'),
        _record(engine, 103, 'stop processing'),
        _record(engine, 103, 'processing task', task=3),
        _record(engine, 104, 'n_gen = 10 , tg = 10 t/s , tg_3s = 20', task=3),
    ]
    clock[0] = 105
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].generation == 20
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[-1].generation == 20
    assert snapshot.history[-1].generation_quality == Quality.CARRIED_FORWARD


def test_compaction_invalidates_context_without_inventing_replacement(online_engine, monkeypatch):
    """Explicit compaction clears occupancy and counter continuity."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 102, 'prompt processing progress n_tokens = 100 n_past = 80'),
        _record(engine, 104, 'context shift, compaction'),
    ]
    clock[0] = 105
    snapshot = engine.snapshot(2)
    assert snapshot.history[-1].context is None
    assert engine.requests[('runner', '1', '2')]['samples'] == []
    assert 'prefill_sample' not in engine.requests[('runner', '1', '2')]
    engine.journal._records = [_record(engine, 106, 'prompt processing progress n_tokens = 100 n_past = 30')]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.history[-1].context == 30 / 8192 * 100
    assert snapshot.history[-1].prefill is None


def test_final_summary_count_does_not_refresh_context(online_engine, monkeypatch):
    """Final reporting counts remain separate from live occupancy evidence."""
    import olmon.core.telemetry as telemetry
    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 102, 'prompt processing progress n_tokens = 100 n_past = 50'),
        _record(engine, 104, 'n_gen = 10 , tg = 10 t/s , tg_3s = 12'),
    ]
    clock[0] = 105
    engine.snapshot(2)
    engine.journal._records = [
        _record(engine, 108, 'eval time = 100 ms / 1000 tokens (20 ms per token, 50 tokens per second)'),
    ]
    clock[0] = 110
    snapshot = engine.snapshot(3)
    assert snapshot.requests[0].tokens == 1000
    assert snapshot.history[-1].context == 110 / 8192 * 100
    assert snapshot.history[-1].context_quality == Quality.CARRIED_FORWARD


def test_proc_boot_uuid_matches_journal_hex(offline_engine, monkeypatch):
    """Accept the same boot ID in the representations Linux actually emits."""
    import olmon.core.telemetry as telemetry

    boot_id = '12345678-1234-4321-abcd-123456789abc'
    monkeypatch.setattr(telemetry.Path, 'read_text', lambda self: boot_id + '\n')
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: 100)
    engine = offline_engine('http://localhost', 5)
    record = _record(engine, 99, 'processing task')
    record['_BOOT_ID'] = boot_id.replace('-', '')
    engine.event(record)
    assert engine.requests[('runner', '1', '2')]['start'] == 99


def test_context_estimate_without_absolute_position(online_engine, monkeypatch):
    """Decode can seed an estimate from the attributable prompt length."""
    import olmon.core.telemetry as telemetry

    clock = [100.0]
    monkeypatch.setattr(telemetry.time, 'monotonic', lambda: clock[0])
    engine = online_engine('http://localhost', 5)
    engine.snapshot(1)
    engine.journal._records = [
        _record(engine, 101, 'new prompt, n_ctx_slot = 8192 task.n_tokens = 100'),
        _record(engine, 102, 'prompt processing, n_tokens = 25, progress = 0.25, t = 1 s / 25 tokens per second'),
    ]
    clock[0] = 105
    assert engine.snapshot(2).history[-1].context == 25 / 8192 * 100
    engine.journal._records = [_record(engine, 106, 'n_gen = 20, tg = 10 t/s, tg_3s = 12')]
    clock[0] = 110
    assert engine.snapshot(3).history[-1].context == 100.0 * 120 / 8192
    engine.journal._records = [
        _record(engine, 111, 'context shift'),
        _record(engine, 112, 'n_gen = 30, tg = 10 t/s, tg_3s = 12'),
    ]
    clock[0] = 115
    assert engine.snapshot(4).history[-1].context is None
