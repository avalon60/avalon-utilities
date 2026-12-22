"""Shared telemetry engine for OLMON.

The engine owns request tracking, prefill reconstruction, LOCF, peaks, context
estimation and history management. It produces a fully interpreted :class:`
Snapshot` each cycle that both the terminal and web presentations consume, so
that monitoring and statistical processing is implemented once.

The engine is independent of any presentation layer: it does not import or
emit terminal rendering, ANSI sequences, HTML, JavaScript or web framework
components.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import socket
import threading
import time
from typing import Any, Optional

from olmon.core.formatting import duration, expiry
from olmon.core.history import TERMINAL_VISIBLE_MAX, HistoryBuffer
from olmon.core.journal import Journal
from olmon.core.models import (
    HostInfo,
    ModelInfo,
    Quality,
    RequestInfo,
    ResourceReading,
    Snapshot,
    ThroughputSample,
)
from olmon.core.ollama_api import get_models, get_version
from olmon.core.resources import ResourceCollector

_FRESH_WINDOW = 15


def _fmt_rate(value: Any) -> Optional[float]:
    """Return a usable numeric rate, otherwise ``None``."""
    return value if isinstance(value, (int, float)) else None


class TelemetryEngine:
    """Track independently identified requests and local system readings.

    All accumulated statistics and history are held here. Presentation layers
    read snapshots rather than manipulating this state directly.
    """

    def __init__(self, base: str, interval: float, stale_after: float = math.inf,
                 locf: bool = True, show_legend: bool = True,
                 retention_seconds: float | None = None) -> None:
        """Create an engine for the configured Ollama endpoint.

        Args:
            base: The HTTP base URL of the Ollama service.
            interval: The refresh interval in seconds.
            stale_after: Maximum hold age in seconds for eligible carries.
            locf: Whether carried-forward throughput is enabled.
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
        self.journal = Journal()
        self.resources = ResourceCollector()
        self.chart_since = time.monotonic()
        self.requests: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.peak: Optional[float] = None
        self.prefill_peak: Optional[float] = None
        self.prefill_pending: list[float] = []
        self.prefill_windows: list[tuple[float, float, float]] = []
        self.reconstructed: set[float] = set()
        self.history_barriers: set[float] = set()
        self.prefill_hold_seed: Optional[tuple[float, float]] = None
        self.context_model: Optional[tuple[Any, ...]] = None
        self.last_context: Optional[tuple[int, int]] = None
        self.context_model_since = 0.0
        self.last_activity: Optional[float] = None
        self.loading_until = 0.0
        self.invocation = ''
        self.last_update: Optional[dt.datetime] = None
        self._cycle_appended: Optional[ThroughputSample] = None
        self._cycle_corrections: list[ThroughputSample] = []
        self._lock = threading.RLock()

    def reset(self) -> None:
        """Reset accumulated observations without inventing request starts."""
        self.requests.clear()
        self.chart_since = time.monotonic()
        self.history.clear()
        self.prefill_windows.clear()
        self.prefill_pending.clear()
        self.prefill_hold_seed = None
        self.reconstructed.clear()
        self.history_barriers.clear()
        self.context_model = None
        self.last_context = None
        self.context_model_since = 0.0
        self.peak = None
        self.prefill_peak = None
        self.last_activity = None

    def close(self) -> None:
        """Release the journal follower and any external handles."""
        self.journal.close()

    def event(self, record: dict[str, Any]) -> None:
        """Interpret a known runner journal message, retaining unknowns as unknown.

        Args:
            record: A decoded journal JSON record.
        """
        message = record.get('MESSAGE', '')
        if not isinstance(message, str):
            return
        now = time.monotonic()
        invocation = str(record.get('_SYSTEMD_INVOCATION_ID', ''))
        if invocation and self.invocation and invocation != self.invocation:
            self.requests.clear()
            self.prefill_pending.clear()
        if invocation:
            self.invocation = invocation
        if re.search(r'loading model|starting llama server|loading weights', message, re.I):
            self.loading_until = now + 30
        match = re.search(r'\bid\s+(\d+)\s*\|\s*task\s+(-?\d+)', message)
        if not match or match.group(2) == '-1':
            return
        # _STREAM_ID separates runner streams even when systemd reports the same PID.
        stream = str(record.get('_STREAM_ID') or record.get('_PID') or '')
        if not stream:
            return
        key = (stream, match.group(1), match.group(2))
        req = self.requests.get(key)
        if req is None:
            req = {'state': 'unknown', 'start': None, 'samples': [], 'updated': now}
            self.requests[key] = req
        req['updated'] = now
        if 'processing task' in message:
            for field in ('current', 'last', 'prefill_live', 'prefill_last', 'prefill_sample'):
                req.pop(field, None)
            req.update(state='prompt', start=now)
            req.pop('prefill_start', None)
            req.pop('decode_start', None)
        prompt = re.search(r'new prompt,\s*n_ctx_slot\s*=\s*(\d+).*?task\.n_tokens\s*=\s*(\d+)', message)
        if prompt:
            req['prefill_start'] = now
            req.update(state='prompt', capacity=int(prompt.group(1)), context=int(prompt.group(2)))
        sample = re.search(r'n_gen\s*=\s*(\d+)\s*,\s*tg\s*=\s*([\d.]+)\s*t/s\s*,\s*tg_3s\s*=\s*([\d.]+)', message)
        if sample:
            req.setdefault('decode_start', now)
            tokens, average, current = int(sample.group(1)), float(sample.group(2)), float(sample.group(3))
            req.update(state='generating', tokens=tokens, average=average, current=current, last=now)
            self._append_sample(req, now, tokens)
            self.last_activity = now
            self.peak = max(self.peak or 0, current)
        # Runner timing summaries may arrive only after decoding completes.
        timing = re.search(r'prompt eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)', message)
        if timing:
            elapsed, count, rate = float(timing.group(1)), int(timing.group(2)), float(timing.group(3))
            req.update(prompt_rate=rate, prompt_tokens=count, prompt_seconds=elapsed / 1000)
            if count > 0 and elapsed > 0:
                start = req.get('prefill_start')
                end = start + elapsed / 1000 if start is not None else None
                if end is not None and end <= min(now, req.get('decode_start', now)) + 0.1:
                    self.prefill_windows.append((start, end, rate))
                else:
                    self.prefill_pending.append(rate)
                self.prefill_peak = max(self.prefill_peak or 0, rate)
        # Current llama.cpp runners report prompt position and a cumulative processing rate.
        live_prompt = re.search(
            r'prompt processing,\s*n_tokens\s*=\s*(\d+),\s*progress\s*=\s*([\d.]+),\s*t\s*=\s*([\d.]+)\s*s\s*/\s*([\d.]+)\s*tokens per second',
            message)
        if live_prompt and req['state'] in ('prompt', 'unknown'):
            processed, progress_fraction, elapsed, reported_rate = live_prompt.groups()
            processed = int(processed)
            req.update(state='prompt', prefill_processed=processed,
                       prompt_rate=float(reported_rate), prompt_progress=float(progress_fraction))
            previous = req.get('prefill_sample')
            stamp = self._monotonic_stamp(record)
            if stamp is not None:
                if previous and stamp > previous[0] and processed > previous[1]:
                    rate = (processed - previous[1]) / (stamp - previous[0])
                    req.update(prefill_live=rate, prefill_last=now)
                    self.prefill_pending.append(rate)
                    self.prefill_peak = max(self.prefill_peak or 0, rate)
                req['prefill_sample'] = (stamp, processed)
        # Some llama runners emit incremental prompt processing counters.
        progress = re.search(r'prompt processing progress.*?n_tokens\s*=\s*(\d+).*?n_past\s*=\s*(\d+)', message)
        if progress and req['state'] in ('prompt', 'unknown'):
            req['state'] = 'prompt'
            total, processed = map(int, progress.groups())
            req['prefill_processed'] = processed
            previous = req.get('prefill_sample')
            stamp = self._monotonic_stamp(record)
            if stamp is not None:
                if previous and stamp > previous[0] and processed > previous[1]:
                    rate = (processed - previous[1]) / (stamp - previous[0])
                    req.update(prefill_live=rate, prefill_last=now)
                    self.prefill_pending.append(rate)
                    self.prefill_peak = max(self.prefill_peak or 0, rate)
                req['prefill_sample'] = (stamp, processed)
        final = re.search(r'(?<!prompt )eval time\s*=.*?/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)', message)
        if final:
            req['tokens'], req['average'] = int(final.group(1)), float(final.group(2))
        if 'stop processing' in message or 'slot      release' in message:
            req['state'] = 'complete'
        for oldkey, old in list(self.requests.items()):
            if old['state'] == 'complete' and now - old['updated'] > 300:
                del self.requests[oldkey]

    @staticmethod
    def _monotonic_stamp(record: dict[str, Any]) -> Optional[float]:
        """Return the journal record's monotonic timestamp in seconds.

        Args:
            record: A decoded journal JSON record.

        Returns:
            The monotonic timestamp, or ``None`` when absent.
        """
        raw = record.get('__MONOTONIC_TIMESTAMP')
        try:
            return int(raw) / 1e6
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _append_sample(req: dict[str, Any], now: float, tokens: int) -> None:
        """Record a generated-token sample, keeping the last ~60 seconds.

        Args:
            req: The request record.
            now: The current monotonic time.
            tokens: The cumulative generated token count.
        """
        samples = req.setdefault('samples', [])
        samples.append((now, tokens))
        while len(samples) > 1 and samples[1][0] < now - 60:
            samples.pop(0)

    def chart_rates(self, now: float, available: bool, loaded: bool,
                    journal_ok: bool) -> tuple[Optional[float], Optional[float], bool, bool]:
        """Return decode/prefill rates and their carried-forward flags.

        Args:
            now: Current monotonic time.
            available: Whether the API is reachable.
            loaded: Whether any model is loaded.
            journal_ok: Whether the journal follower is healthy.

        Returns:
            Decode rate, prefill rate, decode held, prefill held.
        """
        pending = max(self.prefill_pending, default=None)
        self.prefill_pending.clear()
        since, self.chart_since = self.chart_since, now
        if not available or not journal_ok:
            return None, None, False, False
        active = [r for r in self.requests.values() if r['state'] != 'complete']
        idle = not loaded or (bool(self.requests) and not active)

        def phase(state: str, value: str, stamp: str) -> tuple[Optional[float], bool]:
            requests = [r for r in active if r['state'] == state]
            if not loaded or idle:
                return 0., False
            if not requests:
                known = active and all(r['state'] in ('prompt', 'generating') for r in active)
                return (0., False) if known else (None, False)
            if any(not isinstance(r.get(value), (int, float)) or
                   now - r.get(stamp, -math.inf) >= self.stale_after for r in requests):
                return None, False
            return sum(r[value] for r in requests), any(r[stamp] < since for r in requests)

        decode, decode_held = phase('generating', 'current', 'last')
        prefill, prefill_held = phase('prompt', 'prefill_live', 'prefill_last')
        if pending is not None:
            prefill, prefill_held = pending, False
        return decode, prefill, decode_held, prefill_held

    def reconstruct_prefill(self) -> None:
        """Backfill unknown or held samples using reported prompt averages.

        Only use windows anchored to an observed new-prompt event. Preserve
        fresh measurements and known zero values; never extrapolate forwards.
        """
        for start, end, rate in self.prefill_windows:
            for sample in self.history.items():
                if start <= sample.timestamp < end and (
                        sample.prefill is None
                        or sample.prefill_quality == Quality.CARRIED_FORWARD):
                    sample.prefill = rate
                    sample.prefill_quality = Quality.RECONSTRUCTED
                    self.reconstructed.add(sample.timestamp)
                    self._cycle_corrections.append(sample)
        self.prefill_windows.clear()
        valid = {s.timestamp for s in self.history.items()}
        self.reconstructed &= valid

    def carry_reconstructed_prefill(self) -> None:
        """Extend reconstructed averages across unknown samples until a boundary.

        Retain the source timestamp for finite hold limits. Held samples remain
        distinguishable from observations and can be hidden by the LOCF toggle.
        """
        items = self.history.items()
        last = self.prefill_hold_seed
        seed_capture: Optional[tuple[float, float]] = None
        for i, sample in enumerate(items):
            if sample.timestamp in self.history_barriers or sample.prefill == 0:
                last = None
            elif sample.prefill is not None and sample.prefill_quality != Quality.CARRIED_FORWARD:
                last = (sample.timestamp, sample.prefill)
            elif sample.prefill is None and last is not None:
                if sample.timestamp - last[0] < self.stale_after:
                    sample.prefill = last[1]
                    sample.prefill_quality = Quality.CARRIED_FORWARD
                    self._cycle_corrections.append(sample)
            if i == 0 and len(items) >= self.history.capacity:
                seed_capture = last
        if seed_capture is not None:
            self.prefill_hold_seed = seed_capture
        self.history_barriers &= {s.timestamp for s in items}

    @staticmethod
    def _gen_quality(value: Optional[float], held: bool) -> str:
        """Classify a generation sample's quality."""
        if value is None:
            return Quality.UNKNOWN
        if held:
            return Quality.CARRIED_FORWARD
        if value == 0:
            return Quality.ZERO
        return Quality.OBSERVED

    @staticmethod
    def _prefill_quality(value: Optional[float], held: bool) -> str:
        """Classify a prefill sample's quality before reconstruction."""
        if value is None:
            return Quality.UNKNOWN
        if held:
            return Quality.CARRIED_FORWARD
        if value == 0:
            return Quality.ZERO
        return Quality.OBSERVED

    @staticmethod
    def _context_quality(value: Optional[float], stale: bool) -> str:
        """Classify a context sample's quality."""
        if value is None:
            return Quality.UNKNOWN
        if stale:
            return Quality.CARRIED_FORWARD
        return Quality.OBSERVED

    def _request_info(self, key: tuple[str, str, str], req: dict[str, Any], now: float,
                      peak: Optional[float], prefill_peak: Optional[float],
                      key_model: bool, attribution: str) -> RequestInfo:
        """Build a fully interpreted request for one tracked inference request.

        Args:
            key: The runner, slot and task identifiers.
            req: The raw request record.
            now: The current monotonic time.
            peak: The session generation peak.
            prefill_peak: The session prefill peak.
            key_model: Whether the request's capacity matches the loaded model.
            attribution: The context attribution string.
        """
        stream, slot, task = key
        age = max(0., now - req.get('last', now)) if 'last' in req else None
        fresh = req['state'] == 'generating' and age is not None and age < max(_FRESH_WINDOW, self.interval * 3)
        samples = req.get('samples', [])
        rolling: Optional[float] = None
        if len(samples) > 1 and samples[-1][0] > samples[0][0] and samples[-1][0] >= now - 60:
            rolling = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0])
        label = ('live' if fresh else
                 'stale / completed' if req.get('current') is not None else req['state'])
        live = req['state'] == 'prompt' and now - req.get('prefill_last', -math.inf) < max(_FRESH_WINDOW, self.interval * 3)
        tokens = req.get('tokens')
        context = None
        if req.get('capacity') and req.get('context') is not None:
            context = req['context'] + req.get('tokens', 0)
        return RequestInfo(
            runner=stream[-8:], slot=slot, task=task, state=req['state'], label=label,
            current=_fmt_rate(req.get('current')), rolling=rolling,
            average=_fmt_rate(req.get('average')), peak=peak,
            tokens=tokens if isinstance(tokens, int) else None,
            duration=(duration(now - req['start']) if req.get('start') and req['state'] != 'complete' else None),
            prefill_live=_fmt_rate(req.get('prefill_live')) if live else None,
            prefill_reported=_fmt_rate(req.get('prompt_rate')), prefill_peak=prefill_peak,
            prompt_tokens=req.get('prompt_tokens') if isinstance(req.get('prompt_tokens'), int) else None,
            prompt_seconds=req.get('prompt_seconds') if isinstance(req.get('prompt_seconds'), (int, float)) else None,
            prompt_position=req.get('prefill_processed') if isinstance(req.get('prefill_processed'), int) else None,
            last_age=(duration(age) + ' ago') if age is not None else None,
            attribution=attribution,
            context_used=context, context_capacity=req.get('capacity') if req.get('capacity') else None,
            context_percent=(100 * context / req['capacity']) if context is not None and req.get('capacity') else None)

    def snapshot(self, sample_number: int, hostname: str = '') -> Snapshot:
        """Collect one fully interpreted telemetry snapshot.

        Args:
            sample_number: The display iteration number since launch.
            hostname: The monitor host name, when known.

        Returns:
            A snapshot describing the current monitoring state.
        """
        for record in self.journal.drain():
            self.event(record)
        models, available = get_models(self.base)
        version = get_version(self.base, available)
        now = time.monotonic()
        self.last_update = dt.datetime.now(dt.timezone.utc)
        active = [(k, r) for k, r in self.requests.items() if r['state'] in ('prompt', 'generating')]
        fresh_window = max(_FRESH_WINDOW, self.interval * 3)
        fresh_requests = [
            r for _, r in active
            if r['state'] == 'generating'
            and now - r.get('last', 0) < fresh_window
            and isinstance(r.get('current'), (int, float))]
        estimates = [
            (r, min(r['capacity'], max(0, r['context'] + r.get('tokens', 0))), r['capacity'])
            for _, r in active
            if isinstance(r.get('capacity'), int) and r['capacity'] > 0
            and r.get('context') is not None
            and (any(r is fresh for fresh in fresh_requests) or
                 (r['state'] == 'prompt' and now - r['updated'] < fresh_window))
        ] if available and models else []
        model = models[0] if available and len(models) == 1 and isinstance(models[0], dict) else None
        key = ((model.get('name'), model.get('digest'), model.get('context_length'), self.invocation)
               if model else None)
        if key != self.context_model:
            if self.context_model is not None:
                self.context_model_since = now
            self.context_model = key
            self.last_context = None
        if key is None:
            self.last_context = None
        matching = [(used, cap) for req, used, cap in estimates
                    if key is not None and cap == key[2] and req['updated'] >= self.context_model_since]
        live_context = max(matching, key=lambda item: item[0] / item[1]) if matching else None
        if live_context is not None:
            self.last_context = live_context
        context_stale = False
        if estimates:
            context_percent = max(100. * used / cap for _, used, cap in estimates)
        elif self.last_context is not None:
            used, cap = self.last_context
            context_percent = 100. * used / cap
            context_stale = True
        else:
            context_percent = None

        if not available:
            state = 'Ollama unavailable'
        elif not models:
            state = 'Loading model' if now < self.loading_until else 'No model loaded'
        elif any(r['state'] == 'generating' and now - r.get('last', 0) < fresh_window for _, r in active):
            state = 'Generating'
        elif any(r['state'] == 'generating' for _, r in active):
            state = 'Generation quiet; possible stall'
        elif any(r['state'] == 'prompt' for _, r in active):
            state = 'Processing prompt'
        else:
            state = ('Activity unknown'
                     if self.journal.status != 'following' or not self.requests
                     else 'Idle / activity unknown')

        host = HostInfo(
            hostname=hostname or socket.gethostname(),
            clock=dt.datetime.now().strftime('%H:%M:%S'),
            endpoint=self.base, version=version, online=available,
            activity=state,
            activity_role=self._activity_role(state, available),
            refresh_interval=self.interval, sample=sample_number,
            journal_status=self.journal.status)

        model_infos = [self._model_info(m, key, live_context) for m in models
                       if isinstance(m, dict)]

        shown = active or sorted(self.requests.items(),
                                 key=lambda x: x[1]['updated'], reverse=True)[:1]
        requests: list[RequestInfo] = []
        for req_key, req in shown:
            attribution = ('Single-model context inferred'
                           if key is not None and any(req is r and cap == key[2] for r, _, cap in estimates)
                           else 'Model attribution unknown')
            requests.append(self._request_info(
                req_key, req, now, self.peak, self.prefill_peak,
                key is not None, attribution))

        decode, prefill, decode_held, prefill_held = self.chart_rates(
            now, available, bool(models), self.journal.status == 'following')
        sample = ThroughputSample(
            now, decode, self._gen_quality(decode, decode_held),
            prefill, self._prefill_quality(prefill, prefill_held),
            context_percent, self._context_quality(context_percent, context_stale),
            wall_ms=int(time.time() * 1000))
        self.history.append(sample)
        self._cycle_appended = sample
        if not available or self.journal.status != 'following':
            self.history_barriers.add(now)
        self.reconstruct_prefill()
        self.carry_reconstructed_prefill()

        resource_readings, shared = self.resources.read_all()
        shared_warning = 'AMD memory may share RAM; do not add totals' if shared else ''
        context_scale = self._context_scale(context_percent, context_stale)
        return Snapshot(host=host, models=model_infos, requests=requests,
                        history=self.history.items(), context_scale=context_scale,
                        resources=resource_readings, shared_ram_warning=shared_warning,
                        last_update_ms=int(time.time() * 1000))

    @staticmethod
    def _activity_role(state: str, available: bool) -> str:
        """Return the terminal palette role for an activity status."""
        if state == 'Generating':
            return 'green'
        if not available:
            return 'red'
        if 'unknown' in state.lower() or 'stall' in state:
            return 'amber'
        return 'blue'

    def _model_info(self, model: dict[str, Any], key: Optional[tuple[Any, ...]],
                    live_context: Optional[tuple[int, int]]) -> ModelInfo:
        """Build a loaded-model record with its context estimate.

        Args:
            model: A raw model object from ``/api/ps``.
            key: The single-model attribution key, or ``None``.
            live_context: The freshest matching context estimate, if any.
        """
        total, gpu = model.get('size'), model.get('size_vram')
        allocation = (f'{100 * gpu / total:.0f}% GPU / {100 * max(0, total - gpu) / total:.0f}% CPU'
                      if isinstance(total, (int, float)) and total > 0
                      and isinstance(gpu, (int, float)) else None)
        details = model.get('details') or {}
        used = cap = None
        quality = 'unknown'
        if key is not None and self.last_context is not None:
            used, cap = self.last_context
            quality = 'estimated' if live_context is not None else 'retained'
        return ModelInfo(
            name=model.get('name', 'Unknown'),
            quantization=details.get('quantization_level', 'N/A'),
            size=total if isinstance(total, int) else None,
            size_vram=gpu if isinstance(gpu, int) else None,
            allocation=allocation,
            context_length=model.get('context_length') if isinstance(model.get('context_length'), int) else None,
            context_used=used,
            context_percent=(100. * used / cap) if used is not None and cap else None,
            context_quality=quality,
            keep_alive=expiry(model.get('expires_at')),
            attribution=('Single-model context inferred' if key is not None
                         else 'Model attribution unknown'))

    def _context_scale(self, context_percent: Optional[float],
                       context_stale: bool) -> Optional[Any]:
        """Compute the adaptive context axis range for the retained history.

        Args:
            context_percent: The latest context estimate, if any.
            context_stale: Whether the latest estimate is retained.

        Returns:
            A :class:`ContextScale`, or ``None`` when no estimate is available.
        """
        from olmon.core.models import ContextScale
        contexts = [s.context for s in self.history.items()
                    if s.context is not None and s.context_quality != Quality.CARRIED_FORWARD]
        if not contexts:
            contexts = [s.context for s in self.history.items() if s.context is not None]
        if not contexts:
            return None
        lo = max(0., math.floor(min(contexts) * 10) / 10)
        hi = min(100., math.ceil(max(contexts) * 10) / 10)
        if hi - lo < 0.2:
            hi = min(100., lo + 0.2)
            lo = max(0., hi - 0.2)
        latest = context_percent
        latest_stale = context_stale or (self.history.items() and
                                         self.history.items()[-1].context is None)
        return ContextScale(lo, hi, latest, latest_stale)
