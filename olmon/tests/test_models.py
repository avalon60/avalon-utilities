"""Tests for the shared telemetry models and their serialisation."""
from __future__ import annotations

import json

from olmon.core import models


def test_quality_keeps_states_distinct():
    # Unknown and zero must remain separate, and carried/reconstructed separate
    # from a fresh observation.
    assert models.Quality.UNKNOWN != models.Quality.ZERO
    assert models.Quality.CARRIED_FORWARD != models.Quality.RECONSTRUCTED
    assert models.Quality.OBSERVED != models.Quality.CARRIED_FORWARD
    # Values are strings so they serialise naturally.
    assert models.Quality.OBSERVED == 'observed'


def _sample(**kw):
    base = dict(timestamp=1.0, generation=1.0, generation_quality='observed',
                prefill=None, prefill_quality='unknown', context=50.0,
                context_quality='observed', wall_ms=1000)
    base.update(kw)
    return models.ThroughputSample(**base)


def _snapshot():
    host = models.HostInfo('host', '12:00:00', 'http://127.0.0.1', '0.34.2',
                           True, 'Generating', 'green', 5.0, 3, 'following')
    model = models.ModelInfo('llama3:8b', 'Q4_K_M', 4000000000, 4000000000,
                             '100% GPU / 0% CPU', 8192, 1000, 12.2, 'estimated',
                             '3h00m', 'Single-model context inferred')
    req = models.RequestInfo('s1', '1', '2', 'generating', 'live', 25.0, 20.0, 20.0,
                             25.0, 100, '1m00s', 5.0, 5.0, 5.0, 50, 10.0, 120,
                             '2s ago', 'Model attribution unknown', 1100, 8192, 13.4)
    scale = models.ContextScale(10.0, 15.0, 12.2, False)
    return models.Snapshot(
        host=host, models=[model], requests=[req], history=[_sample()],
        context_scale=scale,
        resources=[models.ResourceReading('CPU', 12.5, '', 'cpu')],
        shared_ram_warning='', last_update_ms=1000)


def test_snapshot_serialises_to_json():
    payload = _snapshot().to_dict()
    # Must be JSON-encodable and preserve the key sections.
    encoded = json.loads(json.dumps(payload))
    assert encoded['host']['hostname'] == 'host'
    assert encoded['host']['online'] is True
    assert encoded['models'][0]['name'] == 'llama3:8b'
    assert encoded['requests'][0]['state'] == 'generating'
    assert encoded['history'][0]['generation'] == 1.0
    assert encoded['context_scale'] == {'low': 10.0, 'high': 15.0,
                                        'latest': 12.2, 'latest_stale': False}
    assert encoded['resources'][0]['label'] == 'CPU'
    assert encoded['last_update_ms'] == 1000


def test_snapshot_handles_absent_context_scale():
    snap = models.Snapshot(host=_snapshot().host)
    payload = snap.to_dict()
    assert payload['context_scale'] is None
    assert payload['models'] == []
    assert payload['requests'] == []
    assert payload['history'] == []


def test_sample_dict_round_trips_quality_strings():
    sample = _sample(generation_quality=models.Quality.CARRIED_FORWARD,
                     prefill_quality=models.Quality.RECONSTRUCTED)
    d = models.Snapshot._sample_dict(sample)
    assert d['generation_quality'] == 'carried_forward'
    assert d['prefill_quality'] == 'reconstructed'
