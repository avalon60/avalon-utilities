# Author: clive
# Date: 2026-12-28
# Description: ModelInfo gained effective runtime context capacity and
# authoritative session count fields, distinct from the advertised length.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Typed telemetry models shared by every OLMON presentation.

These data classes are the single source of truth consumed by the terminal
dashboard and the web dashboard. They carry both the value and the quality of
each observation so that unknown, zero, carried-forward and reconstructed
samples remain explicitly distinguishable from one another.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class Quality(str, Enum):
    """How a telemetry value was obtained.

    Unknown values must stay distinguishable from confirmed zero values, and
    carried-forward or reconstructed values must stay distinguishable from
    fresh observations.
    """

    OBSERVED = 'observed'
    CALCULATED = 'calculated'
    RECONSTRUCTED = 'reconstructed'
    CARRIED_FORWARD = 'carried_forward'
    ZERO = 'zero'
    UNKNOWN = 'unknown'


@dataclass
class HostInfo:
    """Identity and reachability of the monitored host."""

    hostname: str
    clock: str
    endpoint: str
    version: str
    online: bool
    activity: str
    activity_role: str
    refresh_interval: float
    sample: int
    journal_status: str


@dataclass
class ModelInfo:
    """A single loaded model and its context estimate.

    ``context_length`` is the model's advertised (statically configured)
    capacity. ``context_capacity_runtime`` is the effective per-session
    capacity the server actually runs with, as reported by the server's
    runtime properties; ``context_sessions`` is the authoritative session
    count. The runtime fields stay ``None`` when the server does not
    expose them, and nothing falls back to the advertised value: the
    advertised capacity must never be presented as effective capacity.
    """

    name: str
    quantization: str
    size: Optional[int]
    size_vram: Optional[int]
    allocation: Optional[str]
    context_length: Optional[int]
    context_used: Optional[int]
    context_percent: Optional[float]
    context_quality: str
    keep_alive: str
    attribution: str
    context_capacity_runtime: Optional[int] = None
    context_sessions: Optional[int] = None


@dataclass
class RequestInfo:
    """A single inference request identified by runner, slot and task."""

    runner: str
    slot: str
    task: str
    state: str
    label: str
    current: Optional[float]
    rolling: Optional[float]
    average: Optional[float]
    peak: Optional[float]
    tokens: Optional[int]
    duration: Optional[str]
    prefill_live: Optional[float]
    prefill_reported: Optional[float]
    prefill_peak: Optional[float]
    prompt_tokens: Optional[int]
    prompt_seconds: Optional[float]
    prompt_position: Optional[int]
    last_age: Optional[str]
    attribution: str
    context_used: Optional[int]
    context_capacity: Optional[int]
    context_percent: Optional[float]


@dataclass
class ThroughputSample:
    """One history sample carrying a value and its quality for each series.

    ``timestamp`` is a monotonic clock value used for the engine's hold and
    reconstruction logic. ``wall_ms`` is a UTC wall-clock timestamp (ms) used
    for display and chart time axes, so the two remain independent of NTP.
    """

    timestamp: float
    generation: Optional[float]
    generation_quality: str
    prefill: Optional[float]
    prefill_quality: str
    context: Optional[float]
    context_quality: str
    wall_ms: int = 0


@dataclass
class ResourceReading:
    """A single system resource reading."""

    label: str
    value: Optional[float]
    detail: str
    kind: str


@dataclass
class ContextScale:
    """The adaptive axis range used to render the context series."""

    low: float
    high: float
    latest: Optional[float]
    latest_stale: bool


@dataclass
class Snapshot:
    """A fully interpreted telemetry reading for one refresh cycle."""

    host: HostInfo
    models: list[ModelInfo] = field(default_factory=list)
    requests: list[RequestInfo] = field(default_factory=list)
    history: list[ThroughputSample] = field(default_factory=list)
    context_scale: Optional[ContextScale] = None
    resources: list[ResourceReading] = field(default_factory=list)
    stats: list[ResourceReading] = field(default_factory=list)
    shared_ram_warning: str = ''
    last_update_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialise the snapshot into a JSON-compatible structure.

        Returns:
            A dictionary suitable for JSON encoding.
        """
        return {
            'host': self._host_dict(self.host),
            'models': [self._model_dict(m) for m in self.models],
            'requests': [self._request_dict(r) for r in self.requests],
            'history': [self._sample_dict(s) for s in self.history],
            'context_scale': (
                {'low': self.context_scale.low, 'high': self.context_scale.high,
                 'latest': self.context_scale.latest,
                 'latest_stale': self.context_scale.latest_stale}
                if self.context_scale else None),
            'resources': [{'label': r.label, 'value': r.value, 'detail': r.detail,
                           'kind': r.kind} for r in self.resources],
            'stats': [{'label': r.label, 'value': r.value, 'detail': r.detail,
                       'kind': r.kind} for r in self.stats],
            'shared_ram_warning': self.shared_ram_warning,
            'last_update_ms': self.last_update_ms,
        }

    @staticmethod
    def _host_dict(host: HostInfo) -> dict[str, Any]:
        """Return a JSON mapping for host information."""
        return {
            'hostname': host.hostname, 'clock': host.clock, 'endpoint': host.endpoint,
            'version': host.version, 'online': host.online, 'activity': host.activity,
            'activity_role': host.activity_role, 'refresh_interval': host.refresh_interval,
            'sample': host.sample, 'journal_status': host.journal_status,
        }

    @staticmethod
    def _model_dict(model: ModelInfo) -> dict[str, Any]:
        """Return a JSON mapping for a loaded model."""
        return {
            'name': model.name, 'quantization': model.quantization,
            'size': model.size, 'size_vram': model.size_vram,
            'allocation': model.allocation, 'context_length': model.context_length,
            'context_used': model.context_used, 'context_percent': model.context_percent,
            'context_quality': model.context_quality, 'keep_alive': model.keep_alive,
            'attribution': model.attribution,
            'context_capacity_runtime': model.context_capacity_runtime,
            'context_sessions': model.context_sessions,
        }

    @staticmethod
    def _request_dict(req: RequestInfo) -> dict[str, Any]:
        """Return a JSON mapping for an inference request."""
        return {
            'runner': req.runner, 'slot': req.slot, 'task': req.task,
            'state': req.state, 'label': req.label, 'current': req.current,
            'rolling': req.rolling, 'average': req.average, 'peak': req.peak,
            'tokens': req.tokens, 'duration': req.duration,
            'prefill_live': req.prefill_live, 'prefill_reported': req.prefill_reported,
            'prefill_peak': req.prefill_peak, 'prompt_tokens': req.prompt_tokens,
            'prompt_seconds': req.prompt_seconds, 'prompt_position': req.prompt_position,
            'last_age': req.last_age, 'attribution': req.attribution,
            'context_used': req.context_used, 'context_capacity': req.context_capacity,
            'context_percent': req.context_percent,
        }

    @staticmethod
    def _sample_dict(sample: ThroughputSample) -> dict[str, Any]:
        """Return a JSON mapping for one history sample."""
        return {
            'timestamp': sample.timestamp, 'generation': sample.generation,
            'generation_quality': sample.generation_quality, 'prefill': sample.prefill,
            'prefill_quality': sample.prefill_quality, 'context': sample.context,
            'context_quality': sample.context_quality, 'wall_ms': sample.wall_ms,
        }
