"""Shared telemetry engine for OLMON.

The engine owns request tracking, prefill reconstruction, LOCF, peaks, context
estimation and history management. It produces a fully interpreted :class:`
Snapshot` each cycle that both the terminal and web presentations consume, so
that monitoring and statistical processing is implemented once.

The engine is independent of any presentation layer: it does not import or
emit terminal rendering, ANSI sequences, HTML, JavaScript or web framework
components.
"""
# Author: clive
# Date: 2026-12-24
# Description: Interpret source-time request telemetry for both dashboards.
# Codex-assisted modified.
# Codex SDK reviewability guardrails followed.
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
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
        self.prefill_windows: list[tuple[float, float, float, str, tuple[Any, ...]]] = []
        self.context_model: Optional[tuple[Any, ...]] = None
        self.last_context: Optional[tuple[int, int]] = None
        self.context_model_since = 0.0
        self.last_activity: Optional[float] = None
        self.loading_until = 0.0
        try:
            # Linux exposes a UUID, whilst journald uses contiguous hex digits.
            self.boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-', '').lower()
        except OSError:
            self.boot_id = ''
        self.evidence: dict[str, dict[str, Any]] = {}
        self._evidence_revision = 0
        self._history_evidence_revision = -1
        self._current_evidence_revision = -1
        self.sample_boundaries: dict[float, tuple[Any, ...]] = {}
        self.invocation = ''
        self.last_update: Optional[dt.datetime] = None
        self._cycle_appended: Optional[ThroughputSample] = None
        self._cycle_corrections: list[ThroughputSample] = []
        self._lock = threading.RLock()

    def reset(self) -> None:
        """Reset accumulated observations without inventing request starts."""
        self.requests.clear()
        self.evidence.clear()
        self._evidence_revision += 1
        self.invocation = ''
        self.sample_boundaries.clear()
        self.chart_since = time.monotonic()
        self.history.clear()
        self.prefill_windows.clear()
        self.context_model = None
        self.last_context = None
        self.context_model_since = 0.0
        self.peak = None
        self.prefill_peak = None
        self.last_activity = None

    def close(self) -> None:
        """Release the journal follower and any external handles."""
        self.journal.close()

    def event(self, record: dict[str, Any], *, replay: bool = True) -> None:
        """Retain validated source evidence and replay it in journal order.

        Args:
            record: Decoded journal evidence with local boot and source time.
            replay: Rebuild request state immediately; snapshot ingestion batches
                records before rebuilding once.
        """
        stamp = self._monotonic_stamp(record)
        if (not self.boot_id or stamp is None or stamp < 0 or stamp > time.monotonic()
                or record.get('_BOOT_ID') != self.boot_id
                or not record.get('_SYSTEMD_INVOCATION_ID')):
            return
        identity = str(record.get('__CURSOR') or repr(sorted(record.items())))
        if self.evidence.get(identity) != record:
            self.evidence[identity] = dict(record)
            self._evidence_revision += 1
        if replay:
            self._replay(stamp_limit=time.monotonic())

    def _replay(self, stamp_limit: float) -> None:
        """Rebuild operation state using only evidence available at a point."""
        self.requests.clear()
        self.invocation = ''
        self.prefill_windows.clear()
        self._current_evidence_revision = self._evidence_revision
        for record in sorted(self.evidence.values(), key=lambda item: (
                self._monotonic_stamp(item), str(item.get('__CURSOR', '')))):
            if self._monotonic_stamp(record) <= stamp_limit:
                self._apply_event(record)

    def _apply_event(self, record: dict[str, Any]) -> None:
        """Interpret a known runner journal message, retaining unknowns as unknown.

        Args:
            record: A decoded journal JSON record.
        """
        message = record.get('MESSAGE', '')
        if not isinstance(message, str):
            return
        now = self._monotonic_stamp(record)
        if now is None or now < 0 or now > time.monotonic():
            return
        if record.get('_BOOT_ID') != self.boot_id:
            return
        invocation = str(record.get('_SYSTEMD_INVOCATION_ID', ''))
        if not invocation:
            return
        if invocation and self.invocation and invocation != self.invocation:
            self.requests.clear()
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
        if re.search(r'context[ _-]+shift|compaction|context[ _-]+reset', message, re.I):
            # Keep a compatible anchor to infer unlogged generation at a shift.
            previous_context = req.get('context')
            previous_base = req.get('context_generation_base')
            req['context'] = None
            req['context_reset'] = True
            req['samples'] = []
            for field in ('context_stamp', 'prefill_sample', 'prefill_counter_kind',
                          'prefill_live', 'prefill_last', 'cached_prefix'):
                req.pop(field, None)
            shift = re.search(
                r'context shift, n_keep = (\d+), n_left = (\d+), n_discard = (\d+)', message)
            if shift:
                keep, left, discard = map(int, shift.groups())
                if discard <= left:
                    self._set_context(req, keep + left - discard, now)
                    inferred = None
                    if (req['state'] == 'generating'
                            and isinstance(previous_context, int)
                            and isinstance(previous_base, int)
                            and keep + left >= previous_context):
                        inferred = previous_base + keep + left - previous_context
                        if inferred < req.get('tokens', 0):
                            inferred = None
                    # A shift can include generation after the last printed
                    # counter. Unknown baselines cannot authorise new deltas.
                    req['context_generation_base'] = inferred
        if 'processing task' in message:
            for field in ('current', 'last', 'prefill_live', 'prefill_last', 'prefill_sample'):
                req.pop(field, None)
            reused = req.get('start') is not None
            req.clear()
            req.update(state='prompt', start=now, samples=[], updated=now, reused=reused,
                       awaiting_prompt=True)
            req.pop('prefill_start', None)
            req.pop('decode_start', None)
        prompt = re.search(r'new prompt,\s*n_ctx_slot\s*=\s*(\d+).*?task\.n_tokens\s*=\s*(\d+)', message)
        if prompt:
            # A prompt boundary is sufficient to isolate an operation, even
            # when the runner omitted the earlier processing-task message.
            awaiting = req.get('awaiting_prompt', False)
            reused = req.get('reused', False) or (req.get('start') is not None and not awaiting)
            start = req.get('start') if awaiting else now
            req.clear()
            req.update(state='prompt', start=start, samples=[], updated=now,
                       reused=reused, prefill_start=now)
            req.update(state='prompt', capacity=int(prompt.group(1)),
                       prompt_tokens=int(prompt.group(2)), context=None)
        # Cache trace positions include retained and newly processed tokens.
        # A first received nonzero trace cannot prove the initial prefix.
        absolute = re.search(r'cached n_tokens\s*=\s*(\d+)', message)
        restored = re.search(r'restored context checkpoint.*?n_past\s*=\s*(\d+)', message)
        if req['state'] == 'prompt' and (absolute or restored):
            position = int((absolute or restored).group(1))
            if 'prefill_processed' not in req and position == 0:
                req.setdefault('cached_prefix', position)
            self._set_context(req, position, now)
        sample = re.search(r'n_gen\s*=\s*(\d+)\s*,\s*tg\s*=\s*([\d.]+)\s*t/s\s*,\s*tg_3s\s*=\s*([\d.]+)', message)
        if sample and 'rate_end' not in req:
            if ('decode_start' not in req and not req.get('context_reset')
                    and 'prompt_tokens' in req):
                # Decode confirms prompt completion; rounded progress cannot.
                self._set_context(req, req['prompt_tokens'], now)
                req['context_generation_base'] = 0
            req.setdefault('decode_start', now)
            tokens, average, current = int(sample.group(1)), float(sample.group(2)), float(sample.group(3))
            if tokens < req.get('tokens', 0):
                req['samples'] = []
                req['context'] = None
                req['context_reset'] = True
            req.update(state='generating', tokens=tokens, average=average, current=current, last=now)
            self._append_sample(req, now, tokens)
            self.last_activity = now
            self.peak = max(self.peak or 0, current)
        # Runner timing summaries may arrive only after decoding completes.
        timing = re.search(r'prompt eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)', message)
        if timing and not req.get('reused'):
            elapsed, count, rate = float(timing.group(1)), int(timing.group(2)), float(timing.group(3))
            req.update(prompt_rate=rate, prompt_evaluated=count, prompt_seconds=elapsed / 1000)
            if count > 0 and elapsed > 0:
                start = req.get('prefill_start')
                end = start + elapsed / 1000 if start is not None else None
                if (not req.get('reused') and end is not None
                        and end <= min(now, req.get('decode_start', now))):
                    self.prefill_windows.append((start, end, rate, Quality.RECONSTRUCTED, (invocation, *key, req.get('start'))))
                self.prefill_peak = max(self.prefill_peak or 0, rate)
        # Timing counters count new work; rounded progress includes the cache.
        live_prompt = re.search(
            r'prompt processing,\s*n_tokens\s*=\s*(\d+),\s*progress\s*=\s*([\d.]+),\s*t\s*=\s*([\d.]+)\s*s\s*/\s*([\d.]+)\s*tokens per second',
            message)
        if live_prompt and req['state'] == 'prompt':
            processed, progress_fraction, elapsed, reported_rate = live_prompt.groups()
            processed = int(processed)
            self._progress_context(req, processed, float(progress_fraction), now)
            req.update(state='prompt', prefill_processed=processed,
                       prompt_rate=float(reported_rate), prompt_progress=float(progress_fraction))
            previous = req.get('prefill_sample') if req.get('prefill_counter_kind') == 'position' else None
            stamp = self._monotonic_stamp(record)
            if stamp is not None:
                if previous and processed < previous[1]:
                    req.pop('prefill_live', None)
                    req.pop('prefill_last', None)
                if previous and stamp > previous[0] and processed > previous[1]:
                    rate = (processed - previous[1]) / (stamp - previous[0])
                    req.update(prefill_live=rate, prefill_last=now)
                    self.prefill_windows.append((previous[0], stamp, rate, Quality.OBSERVED, (invocation, *key, req.get('start'))))
                    self.prefill_peak = max(self.prefill_peak or 0, rate)
                req['prefill_sample'] = (stamp, processed)
                req['prefill_counter_kind'] = 'position'
        # Some llama runners emit incremental prompt processing counters.
        progress = re.search(r'prompt processing progress.*?n_tokens\s*=\s*(\d+).*?n_past\s*=\s*(\d+)', message)
        if progress and req['state'] == 'prompt':
            req['state'] = 'prompt'
            total, processed = map(int, progress.groups())
            req['prefill_processed'] = processed
            self._set_context(req, processed, now)
            previous = req.get('prefill_sample') if req.get('prefill_counter_kind') == 'past' else None
            stamp = self._monotonic_stamp(record)
            if stamp is not None:
                if previous and processed < previous[1]:
                    req.pop('prefill_live', None)
                    req.pop('prefill_last', None)
                if previous and stamp > previous[0] and processed > previous[1]:
                    rate = (processed - previous[1]) / (stamp - previous[0])
                    req.update(prefill_live=rate, prefill_last=now)
                    self.prefill_windows.append((previous[0], stamp, rate, Quality.OBSERVED, (invocation, *key, req.get('start'))))
                    self.prefill_peak = max(self.prefill_peak or 0, rate)
                req['prefill_sample'] = (stamp, processed)
                req['prefill_counter_kind'] = 'past'
        final = re.search(r'(?<!prompt )eval time\s*=.*?/\s*(\d+)\s*tokens\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)', message)
        if final and not req.get('reused'):
            req['summary_tokens'], req['average'] = int(final.group(1)), float(final.group(2))
            req['rate_end'] = now
        if 'stop processing' in message or 'slot      release' in message:
            req.setdefault('rate_end', now)
            req['state'] = 'complete'
        for oldkey, old in list(self.requests.items()):
            if old['state'] == 'complete' and now - old['updated'] > 300:
                del self.requests[oldkey]

    @staticmethod
    def _set_context(req: dict[str, Any], position: int, stamp: float) -> None:
        """Anchor an attributable position without counting generation twice."""
        capacity = req.get('capacity')
        if not capacity or not 0 <= position <= capacity:
            req['context'] = None
            req.pop('context_stamp', None)
            return
        req.update(context=position, context_stamp=stamp,
                   context_generation_base=req.get('tokens', 0))

    @staticmethod
    def _context_used(req: dict[str, Any]) -> Optional[int]:
        """Add only generation attributable to the occupancy anchor."""
        position = req.get('context')
        if position is None or not req.get('capacity'):
            return None
        baseline = req.get('context_generation_base')
        delta = max(0, req.get('tokens', 0) - baseline) if isinstance(baseline, int) else 0
        return min(req['capacity'], max(0, position + delta))

    def _progress_context(self, req: dict[str, Any], processed: int,
                          fraction: float, stamp: float) -> None:
        """Use compatible retained-prefix or rounded-progress evidence.

        The two-decimal fraction has half a percent rounding uncertainty.
        A decreasing counter or incompatible evidence breaks attribution.
        """
        total = req.get('prompt_tokens')
        previous = req.get('prefill_processed', 0)
        if processed < previous:
            req['context'] = None
            req['context_reset'] = True
            req.pop('cached_prefix', None)
            return
        if not total or req.get('context_reset') or not 0 <= fraction <= 1:
            return
        approximate = round(total * fraction)
        tolerance = total * 0.005 + 1
        prefix = req.get('cached_prefix')
        position = prefix + processed if prefix is not None else approximate
        if (processed > position + tolerance or
                abs(position - approximate) > tolerance):
            req['context'] = None
            req['context_reset'] = True
            return
        if prefix is None and fraction == 0:
            # Rounded zero cannot establish an empty slot.
            return
        self._set_context(req, position, stamp)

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
        except (TypeError, ValueError, OverflowError):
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
        since, self.chart_since = self.chart_since, now
        if not available or not journal_ok:
            return None, None, False, False
        # A final timing ends rate eligibility even if release is delayed.
        # Keep the slot lifecycle separate for context attribution.
        active = [r for r in self.requests.values()
                  if 'rate_end' not in r]
        idle = not loaded or (bool(self.requests) and not active)

        def phase(state: str, value: str, stamp: str) -> tuple[Optional[float], bool]:
            requests = [r for r in active if r['state'] == state]
            if not loaded or idle:
                return 0., False
            if not requests:
                known = active and all(r['state'] in ('prompt', 'generating') for r in active)
                return (0., False) if known else (None, False)
            if any(not isinstance(r.get(value), (int, float)) or
                   now - r.get(stamp, -math.inf) >= min(self.stale_after, max(_FRESH_WINDOW, self.interval * 3)) for r in requests):
                return None, False
            return sum(r[value] for r in requests), any(r[stamp] <= since for r in requests)

        decode, decode_held = phase('generating', 'current', 'last')
        prefill, prefill_held = phase('prompt', 'prefill_live', 'prefill_last')
        if prefill == 0 and any(max(start, since) < min(end, now)
                                for start, end, _, _, _ in self.prefill_windows):
            prefill = None
        if prefill == 0 and any(
                since < self._monotonic_stamp(record) <= now
                and re.search(r'new prompt|prompt processing|processing task',
                              str(record.get('MESSAGE', '')))
                for record in self.evidence.values()):
            prefill = None
        if any(r['state'] == 'generating' for r in active):
            return decode, prefill, decode_held, prefill_held

        # Only a rolling reading in (previous poll, this poll] is fresh.
        completed_observations = [r for r in self.requests.values()
                                  if 'rate_end' in r
                                  and since < r.get('last', -math.inf) <= now
                                  and isinstance(r.get('current'), (int, float))]
        if completed_observations:
            latest = max(completed_observations, key=lambda request: request['last'])
            decode = latest['current']
            decode_held = False
        elif decode == 0 and any(
                'last' not in request
                and request.get('summary_tokens') != 0
                and since < request.get('rate_end', -math.inf) <= now
                for request in self.requests.values()):
            # Neither release nor an average establishes a rolling rate.
            decode = None
        return decode, prefill, decode_held, prefill_held

    def reconstruct_prefill(self) -> None:
        """Backfill unknown or held samples using reported prompt averages.

        Only use windows anchored to an observed new-prompt event. Preserve
        fresh measurements and known zero values; never extrapolate forwards.
        """
        items = self.history.items()
        for index, sample in enumerate(items):
            previous = items[index - 1].timestamp if index else sample.timestamp
            eligible = [(start, end, rate, quality, operation)
                        for start, end, rate, quality, operation in self.prefill_windows
                        if max(start, previous) < min(end, sample.timestamp)]
            observed = [window for window in eligible if window[3] == Quality.OBSERVED]
            if len({window[4] for window in eligible}) > 1:
                continue
            if observed:
                eligible = [max(observed, key=lambda window: (window[1], window[0], window[2]))]
            if len(eligible) == 1 and (sample.prefill is None or
                                      sample.prefill_quality == Quality.CARRIED_FORWARD):
                sample.prefill = eligible[0][2]
                sample.prefill_quality = eligible[0][3]
                self._cycle_corrections.append(sample)
        if items:
            self.prefill_windows[:] = [window for window in self.prefill_windows
                                      if window[1] >= items[0].timestamp]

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
        return Quality.ZERO if value == 0 else Quality.CALCULATED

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
        tokens = req.get('summary_tokens', req.get('tokens'))
        context = None
        if req.get('capacity') and req.get('context') is not None:
            context = self._context_used(req)
        return RequestInfo(
            runner=stream[-8:], slot=slot, task=task, state=req['state'], label=label,
            current=_fmt_rate(req.get('current')), rolling=rolling,
            average=_fmt_rate(req.get('average')), peak=peak,
            tokens=tokens if isinstance(tokens, int) else None,
            duration=(duration(now - req['start']) if req.get('start') and req['state'] != 'complete' else None),
            prefill_live=_fmt_rate(req.get('prefill_live')) if live else None,
            prefill_reported=_fmt_rate(req.get('prompt_rate')), prefill_peak=prefill_peak,
            prompt_tokens=req.get('prompt_evaluated') if isinstance(req.get('prompt_evaluated'), int) else None,
            prompt_seconds=req.get('prompt_seconds') if isinstance(req.get('prompt_seconds'), (int, float)) else None,
            prompt_position=req.get('context') if isinstance(req.get('context'), int) else None,
            last_age=(duration(age) + ' ago') if age is not None else None,
            attribution=attribution,
            context_used=context, context_capacity=req.get('capacity') if req.get('capacity') else None,
            context_percent=(100 * context / req['capacity']) if context is not None and req.get('capacity') else None)

    def _select_context(
            self, key: Optional[tuple[Any, ...]], boundary: float,
            since: float) -> tuple[Optional[tuple[int, int]], bool, list[dict[str, Any]]]:
        """Select context from an operation within the sampled model boundary.

        The selected request supplies both the estimate and its freshness;
        unrelated recent requests cannot refresh a retained winner.
        """
        if key is None or (key[3] and self.invocation != key[3]):
            return None, False, []
        candidates = [request for request in self.requests.values()
                      if request['state'] in ('prompt', 'generating')
                      and request.get('capacity') == key[2]
                      and request.get('context') is not None
                      and request.get('start') is not None
                      and request['start'] >= boundary
                      and request.get('context_stamp', -math.inf) >= boundary]
        if not candidates:
            return None, False, []

        def used(request: dict[str, Any]) -> int:
            return self._context_used(request)

        selected = max(candidates, key=lambda request: (
            used(request) / request['capacity'], request['context_stamp'], request['start']))
        source = selected['context_stamp']
        if isinstance(selected.get('context_generation_base'), int):
            source = max(source, selected.get('last', -math.inf))
        return (used(selected), selected['capacity']), source < since, candidates

    def snapshot(self, sample_number: int, hostname: str = '') -> Snapshot:
        """Collect one fully interpreted telemetry snapshot.

        Args:
            sample_number: The display iteration number since launch.
            hostname: The monitor host name, when known.

        Returns:
            A snapshot describing the current monitoring state.
        """
        # Bound retained evidence even when a source floods the journal. If a
        # start falls outside this horizon, attribution degrades to unknown.
        retained = self.history.items()
        cutoff = (retained[0].timestamp if retained else time.monotonic()) - 300
        before_retention = len(self.evidence)
        self.evidence = {identity: record for identity, record in self.evidence.items()
                         if self._monotonic_stamp(record) >= cutoff}
        if len(self.evidence) != before_retention:
            self._evidence_revision += 1
        records = list(self.journal.drain())
        records.sort(key=lambda record: self._monotonic_stamp(record) or -1)
        for record in records:
            self.event(record, replay=False)
        if len(self.evidence) > 20000:
            newest = sorted(self.evidence.items(),
                            key=lambda item: self._monotonic_stamp(item[1]))[-20000:]
            self.evidence = dict(newest)
            self._evidence_revision += 1
            self.last_context = None
        if self._current_evidence_revision != self._evidence_revision:
            self._replay(time.monotonic())
        models, available = get_models(self.base)
        version = get_version(self.base, available)
        now = time.monotonic()
        self.last_update = dt.datetime.now(dt.timezone.utc)
        active = [(k, r) for k, r in self.requests.items() if r['state'] in ('prompt', 'generating')]
        fresh_window = max(_FRESH_WINDOW, self.interval * 3)
        model = models[0] if available and len(models) == 1 and isinstance(models[0], dict) else None
        key = ((model.get('name'), model.get('digest'), model.get('context_length'), self.invocation)
               if model else None)
        if key != self.context_model:
            if self.context_model is not None and (key is None or key[:3] != self.context_model[:3]):
                self.context_model_since = now
            self.context_model = key
        live_context, context_stale, context_requests = self._select_context(
            key if available and self.journal.status == 'following' else None,
            self.context_model_since, self.chart_since)
        self.last_context = live_context
        context_percent = (100. * live_context[0] / live_context[1]
                           if live_context is not None else None)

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

        model_infos = [self._model_info(m, key, None if context_stale else live_context) for m in models
                       if isinstance(m, dict)]

        shown = active or sorted(self.requests.items(),
                                 key=lambda x: x[1]['updated'], reverse=True)[:1]
        requests: list[RequestInfo] = []
        for req_key, req in shown:
            attribution = ('Single-model context inferred'
                           if any(req is candidate for candidate in context_requests)
                           else 'Model attribution unknown')
            requests.append(self._request_info(
                req_key, req, now, self.peak, self.prefill_peak,
                key is not None, attribution))

        interval_start = self.chart_since
        decode, prefill, decode_held, prefill_held = self.chart_rates(
            now, available, bool(models), self.journal.status == 'following')
        sample = ThroughputSample(
            now, decode, self._gen_quality(decode, decode_held),
            prefill, self._prefill_quality(prefill, prefill_held),
            context_percent, self._context_quality(context_percent, context_stale),
            wall_ms=int(time.time() * 1000))
        self.history.append(sample)
        self._cycle_appended = sample
        self.sample_boundaries[now] = (
            available, bool(models), self.journal.status == 'following',
            key, self.context_model_since, interval_start)
        # Re-evaluate retained points after late evidence without using future
        # counters or request state at an earlier point in time.
        if self._history_evidence_revision != self._evidence_revision:
            ordered = iter(sorted(self.evidence.values(), key=lambda item: (
                self._monotonic_stamp(item), str(item.get('__CURSOR', '')))))
            upcoming = next(ordered, None)
            self.requests.clear()
            self.invocation = ''
            self.prefill_windows.clear()
            for historical in self.history.items():
                if historical.timestamp == now:
                    continue
                before = (historical.generation, historical.generation_quality,
                          historical.prefill, historical.prefill_quality,
                          historical.context, historical.context_quality)
                while upcoming is not None and self._monotonic_stamp(upcoming) <= historical.timestamp:
                    self._apply_event(upcoming)
                    upcoming = next(ordered, None)
                bounds = self.sample_boundaries.get(historical.timestamp)
                if bounds is not None:
                    # The preceding point may already have left the buffer.
                    self.chart_since = bounds[5]
                    historical.context = None
                    historical.context_quality = Quality.UNKNOWN
                    context, held, _ = self._select_context(
                        bounds[3] if all(bounds[:3]) else None, bounds[4], self.chart_since)
                    if context is not None:
                        historical.context = 100. * context[0] / context[1]
                        historical.context_quality = self._context_quality(historical.context, held)
                    gen, prompt_rate, gh, ph = self.chart_rates(historical.timestamp, *bounds[:3])
                    historical.generation = gen
                    historical.generation_quality = self._gen_quality(gen, gh)
                    if historical.prefill_quality not in (Quality.ZERO, Quality.OBSERVED):
                        historical.prefill = prompt_rate if prompt_rate != 0 else None
                        historical.prefill_quality = self._prefill_quality(historical.prefill, ph)
                    after = (historical.generation, historical.generation_quality,
                             historical.prefill, historical.prefill_quality,
                             historical.context, historical.context_quality)
                    if after != before:
                        self._cycle_corrections.append(historical)
            self._replay(now)
            self._history_evidence_revision = self._evidence_revision
        self.chart_since = now
        self.reconstruct_prefill()
        retained = {point.timestamp for point in self.history.items()}
        self.sample_boundaries = {stamp: bounds for stamp, bounds in self.sample_boundaries.items()
                                  if stamp in retained}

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
