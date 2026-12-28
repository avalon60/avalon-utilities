# Author: clive
# Date: 2026-12-27
# Modified: 2026-12-28 - poll /props for the server's effective runtime
# context capacity and session count; utilisation percentages no longer
# depend on the advertised capacity from /v1/models.
# Description: Read-only telemetry engine for the Gufo inference server.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Gufo telemetry engine producing the same snapshots as the Ollama engine.

The engine polls the read-only Gufo HTTP surface (``/health``,
``/v1/models``, ``/props`` and the Prometheus ``/metrics`` scrape) each
cycle and interprets it into the shared
:class:`~olmon.core.models.Snapshot` structures that both dashboards
consume. It never issues mutating calls, so it cannot start, stop,
reconfigure or unload the monitored server.

Telemetry-integrity rules implemented here:

* Throughput rates are measured from cumulative counter deltas, never taken
  from the server's stale between-request rate gauges.
* A counter decrease (server restart) discards the affected deltas and
  re-baselines; it is never shown as a negative rate.
* Missing telemetry stays ``None`` with ``Quality.UNKNOWN``; a confirmed
  zero is reported as ``Quality.ZERO`` only when actually measured.
* Context occupancy comes solely from ``llamacpp:kv_cache_usage_ratio``,
  which excludes retained cache, and is labelled accordingly. It is never
  carried forward or fabricated.
* The advertised capacity from ``/v1/models`` is reported as advertised
  only. Token estimates and the workload denominator use the server's
  effective runtime context from ``/props`` (``n_ctx`` x ``total_slots``)
  and stay unknown when that is unavailable; the advertised value is never
  substituted for it.
* Server-reported rate gauges appear only as clearly labelled statistics.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import socket
import threading
import time
from collections import deque
from typing import Any, Optional

from olmon.core.formatting import duration
from olmon.core.gufo_api import (
    get_health,
    get_metrics,
    get_models,
    get_props,
    served_model,
)
from olmon.core.history import TERMINAL_VISIBLE_MAX, HistoryBuffer
from olmon.core.models import (
    ContextScale,
    HostInfo,
    ModelInfo,
    Quality,
    RequestInfo,
    ResourceReading,
    Snapshot,
    ThroughputSample,
)
from olmon.core.prometheus import get, scalar
from olmon.core.resources import ResourceCollector

_ROLLING_WINDOW = 60.0

# Counters whose movement measures throughput or cache reuse. A decrease in
# any of them indicates a server restart and resets the measurement baselines.
_COUNTERS = (
    'llamacpp:tokens_predicted_total',
    'llamacpp:prompt_tokens_total',
    'llamacpp:prompt_tokens_cached_total',
)

# Counters anchored at monitor start (and re-anchored after a restart) to
# report "since reset" statistics alongside the cumulative figures.
_SINCE_RESET_COUNTERS = (
    'llamacpp:spec_decode_num_draft_tokens_total',
    'llamacpp:spec_decode_num_accepted_tokens_total',
)


def _sum_samples(families: dict, name: str) -> Optional[float]:
    """Return the sum of every labelled series of one counter family."""
    family = get(families, name)
    return sum(family.samples.values()) if family else None


def _label_value(key: str, label: str) -> Optional[str]:
    """Extract one label value from a rendered Prometheus label block."""
    match = re.search(label + r'="([^"]*)"', key)
    return match.group(1) if match else None


def _as_int(value: Any) -> Optional[int]:
    """Return a finite numeric value as an int, otherwise ``None``."""
    if isinstance(value, (int, float)) and math.isfinite(value):
        return int(value)
    return None


class GufoTelemetryEngine:
    """Poll one Gufo server and interpret its metrics into snapshots.

    All accumulated statistics and history are held here. Presentation layers
    read snapshots rather than manipulating this state directly. The engine
    exposes the same interface the web service and terminal loop expect of
    any telemetry engine (``snapshot``, ``reset``, ``close``, ``history``,
    ``_lock``, ``_cycle_appended``, ``_cycle_corrections``, ``interval``).
    """

    def __init__(self, base: str, interval: float, stale_after: float = math.inf,
                 locf: bool = True, show_legend: bool = True,
                 retention_seconds: float | None = None) -> None:
        """Create an engine for the configured Gufo endpoint.

        Args:
            base: The HTTP base URL of the Gufo service.
            interval: The refresh interval in seconds.
            stale_after: Maximum carry age in seconds for eligible carries.
            locf: Whether carried-forward throughput is enabled for display.
            show_legend: Whether the terminal legend is shown by default.
            retention_seconds: Optional web history retention ceiling.
        """
        self.base = base
        self.interval = interval
        self.stale_after = stale_after
        self.locf = locf
        self.show_legend = show_legend
        if retention_seconds and math.isfinite(retention_seconds):
            maxlen = max(TERMINAL_VISIBLE_MAX, int(retention_seconds / interval))
        else:
            maxlen = TERMINAL_VISIBLE_MAX
        self.history = HistoryBuffer(maxlen, retention_seconds)
        self.resources = ResourceCollector()
        self.peak: Optional[float] = None
        self.prefill_peak: Optional[float] = None
        self._lock = threading.RLock()
        self._baselines: dict[str, tuple[float, float]] = {}
        self._start_values: dict[str, float] = {}
        self._gen_window: deque = deque()
        self._last_rates: Optional[tuple[float, Optional[float], Optional[float]]] = None
        self._last_gen_move: Optional[float] = None
        self._cycle_appended: Optional[ThroughputSample] = None
        self._cycle_corrections: list[ThroughputSample] = []

    def reset(self) -> None:
        """Clear accumulated observations and history without touching the server."""
        self.history.clear()
        self._baselines.clear()
        self._start_values.clear()
        self._gen_window.clear()
        self._last_rates = None
        self._last_gen_move = None
        self.peak = None
        self.prefill_peak = None

    def close(self) -> None:
        """Release external handles. GufoMon holds none; kept for parity."""

    def snapshot(self, sample_number: int, hostname: str = '') -> Snapshot:
        """Collect one fully interpreted telemetry snapshot.

        Args:
            sample_number: The display iteration number since launch.
            hostname: The monitor host name, when known.

        Returns:
            A snapshot describing the current monitoring state.
        """
        now = time.monotonic()
        families, metrics_ok = get_metrics(self.base)
        models, models_ok = get_models(self.base)
        props, _ = get_props(self.base)
        healthy, _ = get_health(self.base)
        reachable = metrics_ok or models_ok or healthy or props is not None

        model = served_model(models) if models_ok else None
        advertised = (_as_int(model.get('context_length'))
                      if isinstance(model, dict) else None)
        runtime_capacity, sessions = self._runtime_capacity(props)

        rates, restarted = self._advance_counters(families, now) if metrics_ok else ({}, False)
        gen_rate = rates.get(_COUNTERS[0])
        prefill_rate = rates.get(_COUNTERS[1])
        cache_rate = rates.get(_COUNTERS[2])
        gen_tokens = scalar(families, _COUNTERS[0]) if metrics_ok else None
        prompt_tokens = scalar(families, _COUNTERS[1]) if metrics_ok else None
        decode_seconds = scalar(families, 'llamacpp:tokens_predicted_seconds_total') \
            if metrics_ok else None
        prompt_seconds = scalar(families, 'llamacpp:prompt_seconds_total') if metrics_ok else None
        processing = scalar(families, 'llamacpp:requests_processing') if metrics_ok else None
        deferred = scalar(families, 'llamacpp:requests_deferred') if metrics_ok else None
        kv_ratio = scalar(families, 'llamacpp:kv_cache_usage_ratio') if metrics_ok else None

        rolling = self._rolling_rate(now, gen_tokens, restarted)
        if gen_rate is not None:
            self.peak = max(self.peak or 0.0, gen_rate)
            if gen_rate > 0:
                self._last_gen_move = now
        if prefill_rate is not None:
            self.prefill_peak = max(self.prefill_peak or 0.0, prefill_rate)
        if metrics_ok:
            self._last_rates = (now, gen_rate, prefill_rate)
            for name in _SINCE_RESET_COUNTERS:
                value = scalar(families, name)
                if name not in self._start_values and value is not None:
                    self._start_values[name] = value

        state = self._activity(reachable, processing, deferred, gen_rate, prefill_rate)
        context_percent, context_used = self._context(
            kv_ratio, runtime_capacity, sessions)

        poll_status = ('polling' if metrics_ok else
                       'poll error' if reachable else 'unreachable')
        host = HostInfo(
            hostname=hostname or socket.gethostname(),
            clock=dt.datetime.now().strftime('%H:%M:%S'),
            endpoint=self.base, version='Unknown', online=reachable,
            activity=state,
            activity_role=self._activity_role(state, reachable),
            refresh_interval=self.interval, sample=sample_number,
            journal_status=poll_status)

        model_infos = [self._model_info(model, advertised, runtime_capacity,
                                        sessions, context_percent,
                                        context_used)] \
            if isinstance(model, dict) else []
        reported_prefill = scalar(families, 'llamacpp:prompt_tokens_seconds') if metrics_ok else None
        requests = [self._workload_info(metrics_ok, gen_rate,
                                        prefill_rate, rolling, gen_tokens,
                                        prompt_tokens, decode_seconds, prompt_seconds,
                                        reported_prefill, context_percent,
                                        context_used, runtime_capacity, sessions,
                                        state)] \
            if reachable else []

        sample = self._sample(now, metrics_ok, gen_rate, prefill_rate,
                              context_percent)
        self.history.append(sample)
        self._cycle_appended = sample
        self._cycle_corrections = []

        resource_readings, shared = self.resources.read_all()
        stats = self._stats(families, cache_rate, processing, deferred) if metrics_ok else []
        return Snapshot(host=host, models=model_infos, requests=requests,
                        history=self.history.items(),
                        context_scale=self._context_scale(context_percent),
                        resources=resource_readings, stats=stats,
                        shared_ram_warning=('AMD memory may share RAM; do not add totals'
                                            if shared else ''),
                        last_update_ms=int(time.time() * 1000))

    def _advance_counters(self, families: dict,
                          now: float) -> tuple[dict[str, Optional[float]], bool]:
        """Advance counter baselines and return this cycle's measured rates.

        A counter smaller than its baseline indicates a server restart: the
        baselines and rolling window are cleared and no rates are produced
        for the cycle, so a reset is never reported as a negative rate.

        Args:
            families: The parsed metric families of this cycle's scrape.
            now: The current monotonic time.

        Returns:
            A pair of the per-counter rate mapping and the restart flag.
        """
        values = {name: scalar(families, name) for name in _COUNTERS}
        restarted = any(
            value is not None and (baseline := self._baselines.get(name)) is not None
            and value < baseline[1]
            for name, value in values.items())
        if restarted:
            self._baselines.clear()
            self._gen_window.clear()
            self._start_values.clear()
        rates: dict[str, Optional[float]] = {}
        for name, value in values.items():
            if value is None:
                rates[name] = None
                continue
            baseline = self._baselines.get(name)
            if baseline is None:
                self._baselines[name] = (now, value)
                rates[name] = None
                continue
            stamp, previous = baseline
            self._baselines[name] = (now, value)
            delta = value - previous
            if delta < 0 or now <= stamp:
                rates[name] = None
            else:
                rates[name] = delta / (now - stamp)
        return rates, restarted

    def _rolling_rate(self, now: float, gen_tokens: Optional[float],
                      restarted: bool) -> Optional[float]:
        """Return the generation rate over the retained ~60-second window.

        Args:
            now: The current monotonic time.
            gen_tokens: The cumulative generated token count, when available.
            restarted: Whether a server restart invalidated the window.

        Returns:
            The windowed rate, or ``None`` when the window is too short.
        """
        if gen_tokens is not None and not restarted:
            self._gen_window.append((now, gen_tokens))
        while self._gen_window and self._gen_window[0][0] < now - _ROLLING_WINDOW:
            self._gen_window.popleft()
        if len(self._gen_window) >= 2 and self._gen_window[-1][0] > self._gen_window[0][0]:
            first, last = self._gen_window[0], self._gen_window[-1]
            return (last[1] - first[1]) / (last[0] - first[0])
        return None

    @staticmethod
    def _activity(reachable: bool, processing: Optional[float],
                  deferred: Optional[float], gen_rate: Optional[float],
                  prefill_rate: Optional[float]) -> str:
        """Classify the server's activity from gauges and counter movement.

        Args:
            reachable: Whether any Gufo endpoint answered this cycle.
            processing: The in-flight request gauge, when scraped.
            deferred: The queued request gauge, when scraped.
            gen_rate: The measured generation rate, when available.
            prefill_rate: The measured prefill rate, when available.

        Returns:
            A human-readable activity state.
        """
        if not reachable:
            return 'Gufo unavailable'
        generating = gen_rate is not None and gen_rate > 0
        prompting = prefill_rate is not None and prefill_rate > 0
        if processing is not None and processing > 0:
            return ('Generating' if generating else
                    'Processing prompt' if prompting else 'Activity unknown')
        if deferred is not None and deferred > 0:
            return f'Queued ({int(deferred)} deferred)'
        if processing == 0:
            # The gauge directly reports nothing in flight; counter movement
            # within the interval simply means it completed before this poll.
            return 'Idle'
        return 'Activity unknown'

    @staticmethod
    def _activity_role(state: str, reachable: bool) -> str:
        """Return the terminal palette role for an activity status."""
        if state == 'Generating':
            return 'green'
        if not reachable:
            return 'red'
        if 'unknown' in state.lower() or 'queued' in state.lower():
            return 'amber'
        return 'blue'

    @staticmethod
    def _runtime_capacity(props: Optional[dict]) -> tuple[Optional[int], Optional[int]]:
        """Extract the server's effective runtime context and session count.

        ``GET /props`` reflects the running server (llama-server's shape):
        ``default_generation_settings.n_ctx`` is the effective per-session
        context actually configured at load time, and ``total_slots`` is the
        configured session count. Both are validated as positive integers;
        anything missing, malformed or non-positive stays ``None`` rather
        than falling back to any advertised or observed value.

        Args:
            props: The parsed ``/props`` body, or ``None`` when unavailable.

        Returns:
            A pair of the per-session runtime context and the session
            count, either ``None`` when not reliably established.
        """
        if not isinstance(props, dict):
            return None, None
        settings = props.get('default_generation_settings')
        capacity = _as_int(settings.get('n_ctx')) if isinstance(settings, dict) else None
        if capacity is not None and capacity <= 0:
            capacity = None
        sessions = _as_int(props.get('total_slots'))
        if sessions is not None and sessions <= 0:
            sessions = None
        return capacity, sessions

    @staticmethod
    def _context(kv_ratio: Optional[float], runtime_capacity: Optional[int],
                 sessions: Optional[int]) -> tuple[Optional[float], Optional[int]]:
        """Compute in-flight context occupancy from the reported ratio.

        The ratio measures in-flight tokens over the server's total context
        capacity and excludes retained cache, so the result understates true
        KV-cache residency and is labelled as such by callers. The
        percentage therefore needs no capacity input of its own: the server
        already normalises by its effective runtime context. The token
        estimate, however, multiplies the ratio by the effective per-session
        capacity and the authoritative session count, so it stays ``None``
        unless both are known; the advertised capacity is never substituted.

        Args:
            kv_ratio: The reported KV-cache usage ratio, when scraped.
            runtime_capacity: The effective per-session runtime context.
            sessions: The configured session count from ``/props``.

        Returns:
            A pair of the occupancy percentage (whenever the ratio is
            scraped) and the token estimate (only when both runtime values
            are known), each ``None`` when unavailable.
        """
        if kv_ratio is None:
            return None, None
        percent = max(0.0, min(100.0, kv_ratio * 100.0))
        if not runtime_capacity or not sessions:
            return percent, None
        total = runtime_capacity * sessions
        used = min(int(kv_ratio * total), total)
        return percent, used

    def _sample(self, now: float, metrics_ok: bool, gen_rate: Optional[float],
                prefill_rate: Optional[float],
                context_percent: Optional[float]) -> ThroughputSample:
        """Build one history sample with honest per-series quality.

        Fresh measurements use ``OBSERVED``/``ZERO``; a failed poll carries
        the last measured rates forward within ``stale_after`` as
        ``CARRIED_FORWARD``. Context is never carried forward: when the ratio
        is unavailable the sample is an unknown gap.

        Args:
            now: The current monotonic time.
            metrics_ok: Whether this cycle's metrics scrape succeeded.
            gen_rate: The measured generation rate, when available.
            prefill_rate: The measured prefill rate, when available.
            context_percent: The in-flight context percentage, when available.

        Returns:
            The sample to append to the history buffer.
        """
        if metrics_ok:
            gen, gen_quality = gen_rate, self._measured_quality(gen_rate)
            prefill, prefill_quality = prefill_rate, self._measured_quality(prefill_rate)
        else:
            gen, prefill = self._carried()
            gen_quality = (Quality.CARRIED_FORWARD if gen is not None else Quality.UNKNOWN)
            prefill_quality = (Quality.CARRIED_FORWARD if prefill is not None
                               else Quality.UNKNOWN)
        if context_percent is None:
            context, context_quality = None, Quality.UNKNOWN
        else:
            context = context_percent
            context_quality = Quality.ZERO if context_percent == 0 else Quality.CALCULATED
        return ThroughputSample(
            now, gen, gen_quality, prefill, prefill_quality,
            context, context_quality, wall_ms=int(time.time() * 1000))

    def _carried(self) -> tuple[Optional[float], Optional[float]]:
        """Return the last measured rates when still eligible to carry.

        Returns:
            A pair of the carried generation and prefill rates, either
            ``None`` when no eligible observation exists.
        """
        if self._last_rates is None:
            return None, None
        stamp, gen, prefill = self._last_rates
        if time.monotonic() - stamp > self.stale_after:
            return None, None
        return gen, prefill

    @staticmethod
    def _measured_quality(rate: Optional[float]) -> str:
        """Classify a measured counter-derived rate."""
        if rate is None:
            return Quality.UNKNOWN
        return Quality.ZERO if rate == 0 else Quality.OBSERVED

    def _model_info(self, model: dict, advertised: Optional[int],
                    runtime_capacity: Optional[int],
                    sessions: Optional[int],
                    context_percent: Optional[float],
                    context_used: Optional[int]) -> ModelInfo:
        """Build the served-model record from ``/v1/models``, ``/props`` and the scrape.

        The model list is server configuration, not load state, so the
        attribution says so. ``context_length`` carries the advertised
        capacity only; the effective per-session runtime capacity and the
        session count come from ``/props`` and stay ``None`` when that
        endpoint is unavailable or malformed. Quantisation, size and
        keep-alive are not exposed by Gufo and stay unavailable rather than
        guessed.

        Args:
            model: The raw served-model entry.
            advertised: The advertised context length, when reported.
            runtime_capacity: The effective per-session runtime context.
            sessions: The configured session count from ``/props``.
            context_percent: The in-flight context percentage, when available.
            context_used: The in-flight token estimate, when available.

        Returns:
            A :class:`ModelInfo` for the served model.
        """
        return ModelInfo(
            name=str(model.get('id') or 'Unknown'),
            quantization='N/A',
            size=None, size_vram=None, allocation=None,
            context_length=advertised,
            context_used=context_used,
            context_percent=context_percent,
            context_quality='calculated' if context_percent is not None else 'unknown',
            keep_alive='N/A',
            attribution='Server configuration; not load state',
            context_capacity_runtime=runtime_capacity,
            context_sessions=sessions)

    def _workload_info(self, metrics_ok: bool,
                       gen_rate: Optional[float], prefill_rate: Optional[float],
                       rolling: Optional[float], gen_tokens: Optional[float],
                       prompt_tokens: Optional[float], decode_seconds: Optional[float],
                       prompt_seconds: Optional[float],
                       reported_prefill: Optional[float],
                       context_percent: Optional[float], context_used: Optional[int],
                       runtime_capacity: Optional[int],
                       sessions: Optional[int],
                       state: str) -> RequestInfo:
        """Build the aggregate workload row Gufo's metrics allow.

        Gufo exposes no per-request identity, so this row describes the whole
        server workload and must not imply per-request attribution.

        Args:
            metrics_ok: Whether this cycle's metrics scrape succeeded.
            gen_rate: The measured generation rate, when available.
            prefill_rate: The measured prefill rate, when available.
            rolling: The ~60-second windowed generation rate, when available.
            gen_tokens: The cumulative generated token count, when available.
            prompt_tokens: The cumulative prompt token count, when available.
            decode_seconds: The cumulative decode time, when available.
            prompt_seconds: The cumulative prompt time, when available.
            reported_prefill: The server-reported prompt rate gauge, when scraped.
            context_percent: The in-flight context percentage, when available.
            context_used: The in-flight token estimate, when available.
            runtime_capacity: The effective per-session runtime context.
            sessions: The configured session count from ``/props``.
            state: The classified activity state.

        Returns:
            A :class:`RequestInfo` describing the aggregate workload.
        """
        carried_gen, carried_prefill = self._carried()
        current = gen_rate if metrics_ok else carried_gen
        average = None
        if (gen_tokens is not None and decode_seconds is not None
                and decode_seconds > 0):
            average = gen_tokens / decode_seconds
        last_age = (None if self._last_gen_move is None else
                    duration(time.monotonic() - self._last_gen_move) + ' ago')
        capacity_total = (runtime_capacity * sessions
                          if runtime_capacity and sessions else None)
        return RequestInfo(
            runner='Aggregate', slot='', task='', state=state,
            label='live' if metrics_ok else 'stale',
            current=current, rolling=rolling, average=average, peak=self.peak,
            tokens=_as_int(gen_tokens), duration=None,
            prefill_live=prefill_rate if metrics_ok else carried_prefill,
            prefill_reported=reported_prefill, prefill_peak=self.prefill_peak,
            prompt_tokens=_as_int(prompt_tokens),
            prompt_seconds=prompt_seconds if isinstance(prompt_seconds, float) else None,
            prompt_position=None, last_age=last_age,
            attribution='Server aggregate; no per-request identity',
            context_used=context_used, context_capacity=capacity_total,
            context_percent=context_percent)

    def _stats(self, families: dict, cache_rate: Optional[float],
               processing: Optional[float],
               deferred: Optional[float]) -> list[ResourceReading]:
        """Build the Gufo-specific statistics rows for this scrape.

        Rows are omitted entirely when their source metric is absent; a
        missing statistic is never presented as zero.

        Args:
            families: The parsed metric families of this cycle's scrape.
            cache_rate: The measured cache-reuse rate, when available.
            processing: The in-flight request gauge, when scraped.
            deferred: The queued request gauge, when scraped.

        Returns:
            The statistics rows, empty when metrics are unavailable.
        """
        rows: list[ResourceReading] = []

        def add(label: str, value: Optional[float], detail: str, kind: str) -> None:
            rows.append(ResourceReading(label, value, detail, kind))

        if processing is not None:
            add('Requests in flight', processing, 'llamacpp:requests_processing', 'count')
        if deferred is not None:
            add('Requests deferred', deferred, 'llamacpp:requests_deferred', 'count')
        completed = _sum_samples(families, 'gufo_request_success_total')
        if completed is not None:
            add('Completed requests', completed, 'by finish reason', 'count')
        preemptions = scalar(families, 'gufo_request_preemptions_total')
        if preemptions is not None:
            add('Preemptions', preemptions, 'stopped to free session state', 'count')
        lost = scalar(families, 'gufo_device_lost_total')
        if lost is not None:
            add('GPU device losses', lost, 'confirmed context losses (stall indicator)', 'count')

        draft = scalar(families, 'llamacpp:spec_decode_num_draft_tokens_total')
        accepted = scalar(families, 'llamacpp:spec_decode_num_accepted_tokens_total')
        if draft is not None and accepted is not None:
            pct = 100.0 * accepted / draft if draft > 0 else None
            add('Spec decode acceptance', pct,
                f'{accepted:,.0f} / {draft:,.0f} draft tokens accepted (cumulative)',
                'percent')
            draft0 = self._start_values.get('llamacpp:spec_decode_num_draft_tokens_total')
            accepted0 = self._start_values.get('llamacpp:spec_decode_num_accepted_tokens_total')
            if draft0 is not None and accepted0 is not None:
                since_draft, since_accepted = draft - draft0, accepted - accepted0
                if since_draft > 0 and since_accepted >= 0:
                    add('Spec acceptance (since reset)', 100.0 * since_accepted / since_draft,
                        'since last monitor or server reset', 'percent')
        lookup = scalar(families, 'gufo_spec_lookup_tokens_total')
        lookup_ok = scalar(families, 'gufo_spec_lookup_accepted_tokens_total')
        if lookup is not None and lookup_ok is not None and lookup > 0:
            add('Prompt-lookup acceptance', 100.0 * lookup_ok / lookup,
                f'{lookup_ok:,.0f} / {lookup:,.0f} tokens accepted (cumulative)', 'percent')
        queries = scalar(families, 'gufo_prefix_cache_queries_total')
        hits = scalar(families, 'gufo_prefix_cache_hits_total')
        if queries is not None and hits is not None and queries > 0:
            add('Prefix-cache hit rate', 100.0 * hits / queries,
                'prompt tokens reused from cache (cumulative)', 'percent')
        if cache_rate is not None:
            add('Cache reuse rate', cache_rate, 'measured from cached-token counter', 'rate')

        for label, name in (
                ('Mean time to first token', 'gufo_time_to_first_token_seconds'),
                ('Mean queue time', 'gufo_request_queue_seconds'),
                ('Mean end-to-end latency', 'gufo_e2e_request_latency_seconds'),
                ('Mean time per output token', 'gufo_time_per_output_token_seconds')):
            family = get(families, name)
            mean = family.histogram_mean() if family else None
            if mean is not None:
                add(label, mean, 'cumulative since server start', 'seconds')

        tokens_max = scalar(families, 'llamacpp:n_tokens_max')
        if tokens_max is not None:
            add('Lifetime max in-flight tokens', tokens_max,
                'largest observed n_tokens (not current occupancy)', 'count')
        reported_gen = scalar(families, 'llamacpp:predicted_tokens_seconds')
        if reported_gen is not None:
            add('Reported generation', reported_gen,
                'server-reported; updates between requests', 'rate')
        reported_prefill = scalar(families, 'llamacpp:prompt_tokens_seconds')
        if reported_prefill is not None:
            add('Reported prefill', reported_prefill,
                'server-reported; updates between requests', 'rate')

        if slot_family := get(families, 'gufo_slot_generated_tokens_total'):
            for key, value in slot_family.samples.items():
                slot = _label_value(key, 'slot') or '?'
                add(f'Session {slot} generated', value, 'per-session generated tokens', 'count')
        return rows

    def _context_scale(self, context_percent: Optional[float]) -> Optional[ContextScale]:
        """Compute the adaptive context axis range for the retained history.

        Gufo context samples are never carried forward, so the latest value
        is never stale.

        Args:
            context_percent: The latest context percentage, if any.

        Returns:
            A :class:`ContextScale`, or ``None`` when no estimate is available.
        """
        contexts = [s.context for s in self.history.items()
                    if s.context is not None
                    and s.context_quality != Quality.CARRIED_FORWARD]
        if not contexts:
            contexts = [s.context for s in self.history.items() if s.context is not None]
        if not contexts:
            return None
        lo = max(0., math.floor(min(contexts) * 10) / 10)
        hi = min(100., math.ceil(max(contexts) * 10) / 10)
        if hi - lo < 0.2:
            hi = min(100., lo + 0.2)
            lo = max(0., hi - 0.2)
        return ContextScale(lo, hi, context_percent, False)