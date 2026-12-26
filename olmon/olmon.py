#!/usr/bin/env python3
# Author: Clive Bostock
# Date: 2026-12-20
# Description: Read-only Ollama monitor with a responsive terminal dashboard.
# Codex-assisted modified.
# Codex SDK reviewability guardrails followed.
"""OLMON: read-only Ollama terminal monitor."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import math
import os
import queue
import re
import select
import shutil
import signal
import socket
import subprocess
import sys
import termios
import textwrap
import threading
import time
import tty
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional


def positive(value: str) -> float:
    """Parse a positive refresh interval.

    Args:
        value: User-supplied value.
    Returns:
        A finite positive interval.
    """
    try:
        result = float(value)
        if not 0 < result < float('inf'):
            raise ValueError
        return result
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a positive finite number') from exc


def count(value: str) -> int:
    """Parse a positive iteration count."""
    try:
        result = int(value)
        if result < 1:
            raise ValueError
        return result
    except ValueError as exc:
        raise argparse.ArgumentTypeError('must be a positive integer') from exc


def address() -> str:
    """Find the configured local service address, falling back to localhost."""
    if os.environ.get('OLLAMA_HOST'):
        return os.environ['OLLAMA_HOST']
    # systemd processes drop-ins in lexical order; later assignments override earlier ones.
    files = ['/etc/systemd/system/ollama.service'] + sorted(glob.glob('/etc/systemd/system/ollama.service.d/*.conf'))
    result = ''
    for path in files:
        try:
            for line in Path(path).read_text().splitlines():
                match = re.search(r'\bOLLAMA_HOST=([^\s"\']+)', line)
                if line.lstrip().startswith('Environment=') and match:
                    result = match.group(1)
        except OSError:
            pass
    return result or '127.0.0.1:11434'


def url_for(host: str) -> str:
    """Normalise an Ollama host to an HTTP base URL."""
    host = host.strip().rstrip('/')
    if '://' not in host:
        host = 'http://' + host
    host = re.sub(r'^(https?://)(?:0\.0\.0\.0|\[::\])(?=[:/]|$)', r'\g<1>127.0.0.1', host)
    return host


def api(base: str, path: str) -> dict[str, Any]:
    """Read one structured Ollama API endpoint without proxying local traffic."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + path, timeout=2) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError('unexpected API response')
    return data


def read(path: str) -> Optional[int]:
    """Read an integer sysfs value if available."""
    try:
        return int(Path(path).read_text().strip())
    except (OSError, ValueError):
        return None


def size(value: Any) -> str:
    """Format a byte count in binary units."""
    if not isinstance(value, (int, float)) or value < 0:
        return 'N/A'
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.1f} {unit}'
        value /= 1024
    return 'N/A'


def duration(seconds: Optional[float]) -> str:
    """Format elapsed or remaining time."""
    if seconds is None:
        return 'N/A'
    seconds = max(0, int(seconds))
    return f'{seconds // 3600}h{seconds % 3600 // 60:02}m' if seconds >= 3600 else f'{seconds // 60}m{seconds % 60:02}s' if seconds >= 60 else f'{seconds}s'


class Journal:
    """Follow new service journal messages in a bounded background queue."""
    def __init__(self) -> None:
        self.events: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=4096)
        self.process: Optional[subprocess.Popen[str]] = None
        self.status = 'unavailable'
        try:
            self.process = subprocess.Popen(['journalctl', '-u', 'ollama', '-n', '0', '-f', '-o', 'json', '--no-pager'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            self.status = 'following'
            threading.Thread(target=self._reader, daemon=True).start()
        except OSError:
            pass

    def _reader(self) -> None:
        """Read journal records without blocking the display loop."""
        assert self.process and self.process.stdout
        for line in self.process.stdout:
            try:
                entry = json.loads(line)
                if isinstance(entry, dict):
                    self.events.put_nowait(entry)
            except (ValueError, queue.Full):
                if self.events.full():
                    self.status = 'overflow; events lost'
        if self.status == 'following':
            self.status = 'stopped or permission denied'

    def close(self) -> None:
        """Stop and reap the journal follower."""
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            if self.process.stdout:
                self.process.stdout.close()


class Monitor:
    """Track independently identified requests and local system readings."""
    def __init__(self, stale_after: float = math.inf, locf: bool = True,
                 show_legend: bool = True) -> None:
        self.interval = 5
        self.show_legend = show_legend
        self.stale_after = stale_after
        self.locf = locf
        self.chart_since = time.monotonic()
        self.requests: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.peak: Optional[float] = None
        self.prefill_peak: Optional[float] = None
        self.prefill_windows: list[tuple[float, float, float]] = []
        self.history_times: collections.deque[float] = collections.deque(maxlen=60)
        self.reconstructed: set[float] = set()
        self.history: collections.deque[tuple[Optional[float], Optional[float], bool, Optional[float], bool, bool]] = collections.deque(maxlen=60)
        self.context_model: Optional[tuple[Any, ...]] = None
        self.last_context: Optional[tuple[int, int]] = None
        self.context_model_since = 0.0
        self.cpu_previous: Optional[tuple[int, int]] = None
        self.last_activity: Optional[float] = None
        self.loading_until = 0.0
        self.invocation = ''
        try:
            self.boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip().replace('-', '').lower()
        except OSError:
            self.boot_id = ''
        self.evidence: dict[str, dict[str, Any]] = {}
        self._evidence_revision = 0
        self._current_evidence_revision = -1
        self.context_boundaries: dict[float, tuple[Any, ...]] = {}

    def reset(self) -> None:
        """Reset accumulated observations without inventing request starts."""
        self.requests.clear()
        self.evidence.clear()
        self.context_boundaries.clear()
        self._evidence_revision += 1
        self.invocation = ''
        self.chart_since = time.monotonic()
        self.history.clear()
        self.history_times.clear()
        self.prefill_windows.clear()
        self.reconstructed.clear()
        self.context_model = None
        self.last_context = None
        self.context_model_since = 0.0
        self.peak = None
        self.prefill_peak = None
        self.last_activity = None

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
                    self.prefill_windows.append((start, end, rate))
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
                    self.prefill_windows.append((previous[0], stamp, rate))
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
                    self.prefill_windows.append((previous[0], stamp, rate))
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
                   now - r.get(stamp, -math.inf) >= min(self.stale_after, max(15, self.interval * 3)) for r in requests):
                return None, False
            return sum(r[value] for r in requests), any(r[stamp] <= since for r in requests)

        decode, decode_held = phase('generating', 'current', 'last')
        prefill, prefill_held = phase('prompt', 'prefill_live', 'prefill_last')
        if prefill == 0 and any(max(start, since) < min(end, now)
                                for start, end, _ in self.prefill_windows):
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
        for start, end, rate in self.prefill_windows:
            for i, stamp in enumerate(self.history_times):
                if start <= stamp < end:
                    decode, context, stale, prefill, dh, ph = self.history[i]
                    if prefill is None or ph:
                        self.history[i] = (decode, context, stale, rate, dh, False)
                        self.reconstructed.add(stamp)
        self.prefill_windows.clear()
        self.reconstructed.intersection_update(self.history_times)
        retained = set(self.history_times)
        self.context_boundaries = {t: b for t, b in self.context_boundaries.items() if t in retained}
        cutoff = (min(retained) if retained else time.monotonic()) - 300
        self.evidence = {k: r for k, r in self.evidence.items()
                         if self._monotonic_stamp(r) >= cutoff}
        if len(self.evidence) > 20000:
            newest = sorted(self.evidence.items(), key=lambda item: self._monotonic_stamp(item[1]))[-20000:]
            self.evidence = dict(newest)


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

    def resources(self) -> list[tuple[str, Optional[float], str]]:
        """Collect Linux CPU, RAM and available GPU utilisation."""
        lines = []
        try:
            vals = [int(x) for x in Path('/proc/stat').read_text().splitlines()[0].split()[1:]]
            total, idle = sum(vals[:8]), vals[3] + vals[4]
            cpu = None
            if self.cpu_previous and total > self.cpu_previous[0]:
                cpu = 100 * (1 - (idle - self.cpu_previous[1]) / (total - self.cpu_previous[0]))
            self.cpu_previous = total, idle
            mem = {m.group(1): int(m.group(2)) * 1024 for m in re.finditer(r'^(\w+):\s+(\d+)', Path('/proc/meminfo').read_text(), re.M)}
            used, totalmem = mem['MemTotal'] - mem['MemAvailable'], mem['MemTotal']
            lines.extend([("CPU", cpu, ""), ("System RAM", 100 * used / totalmem, f"{size(used)} / {size(totalmem)}")])
        except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError):
            lines.extend([('CPU', None, ''), ('System RAM', None, '')])
        nvidia = shutil.which('nvidia-smi')
        if nvidia:
            try:
                output = subprocess.run([nvidia, '--query-gpu=index,utilization.gpu,memory.used,memory.total,temperature.gpu', '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=2, check=True).stdout
                for row in output.splitlines():
                    fields = [x.strip() for x in row.split(',')]
                    if len(fields) == 5:
                        def number(s: str) -> Optional[float]:
                            try:
                                return float(s)
                            except ValueError:
                                return None
                        gpu, used, total, temp = map(number, fields[1:])
                        pct = 100 * used / total if used is not None and total else None
                        lines.extend([(f'NVIDIA {fields[0]}', gpu, f'{fields[4]} C'), (f'GPU {fields[0]} VRAM', pct, f'{fields[2]} / {fields[3]} MiB')])
            except (OSError, subprocess.SubprocessError):
                lines.append(('NVIDIA GPU', None, ''))
        for card in sorted(glob.glob('/sys/class/drm/card[0-9]*')):
            device = card + '/device'
            try:
                vendor = Path(device + '/vendor').read_text().strip()
            except OSError:
                continue
            if vendor != '0x1002':
                continue
            busy, used, total = (read(device + '/' + x) for x in ('gpu_busy_percent', 'mem_info_vram_used', 'mem_info_vram_total'))
            temps = glob.glob(device + '/hwmon/hwmon*/temp1_input')
            temp = read(temps[0]) if temps else None
            pct = 100 * used / total if used is not None and total else None
            lines.extend([(f"AMD {Path(card).name}", busy, f"{temp / 1000:.0f} C" if temp is not None else "N/A"), ("GPU memory", pct, f"{size(used)} / {size(total)}")])
        return lines


def expiry(value: Any) -> str:
    """Calculate a model keep-alive from the API expiry timestamp."""
    try:
        stamp = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return duration((stamp - dt.datetime.now(dt.timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 'N/A'


class Dashboard:
    """Compose width-aware terminal rows without adding runtime dependencies."""

    palette = {
        'title': '1;97;48;5;24', 'heading': '1;38;5;81',
        'normal': '38;5;252', 'muted': '38;5;103',
        'green': '1;38;5;114', 'amber': '1;38;5;221',
        'red': '1;38;5;203', 'blue': '1;38;5;117',
        'purple': '1;38;5;141', 'rule': '38;5;60', 'empty': '38;5;239',
    }

    def __init__(self, width: int, colour: bool, unicode: bool) -> None:
        self.width = max(1, min(width, 104))
        self.colour = colour
        self.unicode = unicode
        self.lines: list[str] = []

    def clean(self, value: Any) -> str:
        """Remove control characters and keep externally supplied text single-width."""
        return ''.join(c if 32 <= ord(c) < 127 else '?' for c in str(value))

    def style(self, value: str, role: str) -> str:
        """Apply one palette colour when colour output is supported."""
        return f'\x1b[{self.palette[role]}m{value}\x1b[0m' if self.colour else value

    def clip(self, value: Any, width: int) -> str:
        """Fit a plain text field to its allocated width."""
        value = self.clean(value)
        if width <= 0:
            return ''
        return value if len(value) <= width else value[:max(0, width - 1)] + '~'

    def text(self, value: Any, role: str = 'normal') -> None:
        """Append a single-width plain-text row."""
        self.lines.append(self.style(self.clip(value, self.width), role))

    def header(self, hostname: str, clock: str, rhs: str) -> None:
        """Render the title and aligned refresh information."""
        left = f' OlMon  /  {hostname} '
        if len(left) + len(clock) + 2 <= self.width:
            self.text(left + clock.rjust(self.width - len(left) - 1) + ' ', 'title')
        else:
            self.text(left, 'title')
        self.text(rhs, 'muted')

    def section(self, name: str, hint: str = '') -> None:
        """Draw a section heading and visually separate it from adjacent data."""
        name = self.clip(name, self.width)
        sep = '─' if self.unicode else '-'
        hint = self.clean(hint)
        if hint and len(name) + len(hint) + 4 <= self.width:
            fill = sep * (self.width - len(name) - len(hint) - 2)
            self.lines.append(self.style(name, 'heading') + ' ' + self.style(fill, 'rule') + ' ' + self.style(hint, 'muted'))
        else:
            fill = sep * max(0, self.width - len(name) - 1)
            self.lines.append(self.style(name, 'heading') + (' ' + self.style(fill, 'rule') if fill else ''))

    def fields(self, fields: list[tuple[str, Any]], value_role: str = 'normal') -> None:
        """Lay out equally sized label/value fields, wrapping on narrow terminals."""
        if not fields:
            return
        pending = [(self.clean(label), self.clean(value)) for label, value in fields]
        while pending:
            group = []
            used = 0
            while pending:
                label, value = pending[0]
                need = len(label) + 1 + len(value)
                if group and used + 2 + need > self.width:
                    break
                group.append(pending.pop(0))
                used += need + (2 if len(group) > 1 else 0)
            extra = max(0, (self.width - used) // max(1, len(group)))
            row = []
            for label, value in group:
                label = self.clip(label, max(0, self.width - 1))
                val = self.clip(value, max(0, self.width - len(label) - 1))
                segment = self.style(label, 'muted') + ' ' + self.style(val, value_role)
                row.append(segment)
            self.lines.append((' ' * (2 + extra)).join(row))

    def rates(self, fields: list[tuple[str, str, str]]) -> None:
        """Present throughput metrics with prominent values and modest captions."""
        if self.width < 48:
            for label, value, role in fields:
                self.text(f'{label}: {value}', role)
            return
        cell = (self.width - 2 * (len(fields) - 1)) // len(fields)
        labels, values = [], []
        for label, value, role in fields:
            labels.append(self.style(self.clip(label, cell).ljust(cell), 'muted'))
            values.append(self.style(self.clip(value, cell).ljust(cell), role))
        self.lines.extend(['  '.join(labels), '  '.join(values)])

    def meter(self, label: str, value: Optional[float], detail: str) -> None:
        """Draw an accessible labelled utilisation meter and its exact value."""
        label = self.clean(label)
        detail = self.clean(detail)
        percentage = f'{value:5.1f}%' if value is not None else '   N/A'
        label_width = min(16, max(8, self.width // 5))
        available = self.width - label_width - len(percentage) - len(detail) - 5
        if available < 5:
            self.text(f'{label}: {percentage}  {detail}')
            return
        width = min(32, available)
        filled = round(max(0, min(100, value or 0)) * width / 100)
        fill, empty = ('━', '─') if self.unicode else ('#', '-')
        role = 'red' if value is not None and value >= 95 else 'amber' if value is not None and value >= 80 else 'blue'
        self.lines.append(
            self.style(self.clip(label, label_width).ljust(label_width), 'muted') + ' ' +
            self.style(fill * filled, role) + self.style(empty * (width - filled), 'empty') + '  ' +
            self.style(percentage, role if value is not None else 'muted') +
            ('  ' + self.style(detail, 'normal') if detail else '')
        )

    def history_charts(
        self, history: collections.deque[tuple[Optional[float], Optional[float], bool, Optional[float], bool, bool]],
        interval: float, locf: bool = True, stale_after: float = math.inf,
        reconstructed: Optional[list[bool]] = None, show_legend: bool = True
    ) -> None:
        """Plot synchronised throughput and estimated context utilisation.

        Args:
            history: Decode, context, context stale, prefill and two held flags.
            interval: Configured refresh interval in seconds.
            locf: Whether to display carried-forward throughput samples.
            stale_after: Maximum hold age in seconds.
            reconstructed: Flags for reconstructed prefill observations.
            show_legend: Whether to display the chart legend.
        """
        if self.width >= 55:
            label_width, scale_width = 15, 15
        elif self.width >= 40:
            label_width, scale_width = 10, 13
        else:
            label_width, scale_width = 7, 10
        chart_width = min(history.maxlen or 60, self.width - label_width - scale_width - 2)
        if chart_width < 1:
            self.section('HISTORY')
            self.text('Terminal too narrow', 'muted')
            return
        samples = list(history)[-chart_width:]
        mode = ('LOCF: ON (unlimited)' if math.isinf(stale_after) else f'LOCF: ON ({stale_after:g}s)') if locf else 'LOCF: OFF'
        hint = f'{len(samples)}/{chart_width} | {interval:g}s | {mode}'
        if len(hint) + 11 > self.width:
            hint = mode
        if len(hint) + 11 > self.width:
            self.text(mode, 'muted')
        self.section('HISTORY', hint)
        rates = [None if held and not locf else rate for rate, _, _, _, held, _ in samples]
        contexts = [context for _, context, _, _, _, _ in samples]
        stale_contexts = [stale for _, _, stale, _, _, _ in samples]
        maximum = max((v for v in rates if v is not None), default=0.)
        maximum = max(1., maximum)
        chars = '▁▂▃▄▅▆▇█' if self.unicode else '.:-=+*#@'

        def row(label: str, values: list[Optional[float]], floor: float, ceiling: float,
                scale: str, role: str, stale: Optional[list[bool]] = None, held: Optional[list[bool]] = None, rebuilt: Optional[list[bool]] = None) -> None:
            """Render one chart row, preserving unknown observations as gaps."""
            padded = [None] * (chart_width - len(values))
            cells = [self.style(' ', 'muted')] * len(padded)
            for index, value in enumerate(values):
                if value is None:
                    cells.append(self.style('?', 'muted'))
                else:
                    idx = max(0, min(7, round((value - floor) / (ceiling - floor) * 7)))
                    glyph = '_' if value == 0 and floor == 0 else chars[idx]
                    is_held = ((held is not None and held[index]) or
                               (stale is not None and stale[index]))
                    if rebuilt is not None and rebuilt[index]:
                        cells.append(self.style(glyph if self.colour else 'r', 'purple'))
                    elif is_held:
                        cells.append(self.dim(glyph, role))
                    else:
                        cells.append(self.style(glyph, role))
            self.lines.append(
                self.style(self.clip(label, label_width).ljust(label_width), 'muted') + ' ' +
                ''.join(cells) + ' ' +
                self.style(self.clip(scale, scale_width).rjust(scale_width), 'muted')
            )

        row('Generation rate' if label_width >= 15 else 'Generation' if label_width >= 10 else 'Gen t/s', rates,
            0., maximum, f'0-{maximum:.1f} t/s' if any(v is not None for v in rates) else 'N/A', 'green', held=[v[4] for v in samples])
        prefill = [None if held and not locf else v for _, _, _, v, _, held in samples]
        prefill_max = max(1., max((v for v in prefill if v is not None), default=0.))
        row('Prefill rate' if label_width >= 15 else 'Prefill', prefill, 0., prefill_max,
            f'0-{prefill_max:.1f} t/s' if any(v is not None for v in prefill) else 'N/A', 'amber', held=[v[5] for v in samples], rebuilt=reconstructed[-len(samples):] if reconstructed else None)
        observed = [v for v, stale in zip(contexts, stale_contexts) if v is not None and not stale]
        if not observed:
            observed = [v for v in contexts if v is not None]
        # The original 0-100% scale only had eight levels. Zoom into the observed
        # range, with a minimum 0.2 percentage-point span and explicit axis labels.
        lo = max(0., math.floor(min(observed) * 10) / 10) if observed else 0.
        hi = min(100., math.ceil(max(observed) * 10) / 10) if observed else 100.
        if hi - lo < 0.2:
            hi = min(100., lo + 0.2)
            lo = max(0., hi - 0.2)
        # Put the latest reading, not the chart scale, at the right of the row.
        # Keep the adaptive scale in the label where there is room.
        latest_context = next((v for _, v, _, _, _, _ in reversed(history) if v is not None), None)
        latest_is_stale = not contexts or contexts[-1] is None or stale_contexts[-1]
        latest_text = ('~' if latest_is_stale else '') + f'{latest_context:.2f}%' if latest_context is not None else 'N/A'
        context_label = 'Context usage' if label_width >= 15 else 'Context' if label_width >= 10 else 'Ctx %'
        row(context_label, contexts, lo, hi, latest_text, 'blue', stale_contexts)
        self.text(f'Context scale: {lo:.1f}-{hi:.1f}%' if observed else 'Context scale: N/A', 'muted')
        if show_legend:
            self.history_legend()

    def dim(self, glyph: str, role: str) -> str:
        """Render a held value in its original colour, but dimmed.

        Args:
            glyph: Chart character at the corresponding magnitude.
            role: Palette role for the underlying series.

        Returns:
            Dimmed ANSI character, or a tilde in monochrome mode.
        """
        return self.style(glyph, role).replace('\x1b[1;', '\x1b[2;', 1) if self.colour else '~'

    def history_legend(self) -> None:
        """Append a width-aware legend for every history chart encoding."""
        self.text('CHART LEGEND', 'heading')
        bar = '█' if self.unicode else '@'
        entries = [
            (bar, self.style(bar, 'green'), 'Observed generation'),
            (bar, self.style(bar, 'amber'), 'Observed prefill'),
            (bar if self.colour else 'r', self.style(bar if self.colour else 'r', 'purple'), 'Reconstructed prefill average'),
            (bar, self.style(bar, 'blue'), 'Estimated context'),
            (bar if self.colour else '~', self.dim(bar, 'green'), 'Held generation (LOCF)'),
            (bar if self.colour else '~', self.dim(bar, 'amber'), 'Held prefill (LOCF)'),
            (bar if self.colour else '~', self.dim(bar, 'blue'), 'Estimated context (LOCF)'),
            ('_', self.style('_', 'muted'), 'Zero'),
            ('?', self.style('?', 'muted'), 'Unknown'),
            ('~', self.style('~', 'muted'), 'Estimate prefix or monochrome held'),
            ('[ ]', self.style('[ ]', 'muted'), 'Unfilled history'),
        ]
        self.text('Context: fresh estimate; LOCF: retained estimate; gaps: unknown.', 'muted')
        parts: list[str] = []
        used = 0
        for marker, styled, description in entries:
            length = len(marker) + 1 + len(description)
            if parts and used + 3 + length > self.width:
                self.lines.append('   '.join(parts))
                parts, used = [], 0
            if length > self.width:
                # Wrap exceptionally narrow terminals without splitting ANSI sequences.
                wrapped = textwrap.wrap(marker + ' ' + description, width=self.width)
                for line in wrapped:
                    self.text(line, 'muted')
                continue
            used += length + (3 if parts else 0)
            parts.append(styled + ' ' + self.style(description, 'muted'))
        if parts:
            self.lines.append('   '.join(parts))

    def finish(self, height: Optional[int]) -> list[str]:
        """Keep exit controls visible even when the terminal height is limited."""
        footer = self.style(self.clip(' Q Quit   R Reset   L LOCF   H Legend   Ctrl+C Exit', self.width), 'muted')
        if height is not None and len(self.lines) + 1 > height:
            if height <= 1:
                return [footer]
            self.lines = self.lines[:max(0, height - 2)]
            self.text('More details: enlarge terminal window', 'amber')
        return self.lines + [footer]


def render(m: Monitor, journal: Journal, base: str, iteration: int, interval: float,
           width: int = 88, height: Optional[int] = None,
           colour: bool = False, unicode: bool = False) -> list[str]:
    """Collect a snapshot and compose the dashboard lines."""
    panel, resources = collect(m, journal, base, iteration, interval, width, colour, unicode)
    return draw(m, panel, resources, height)


def collect(m: Monitor, journal: Journal, base: str, iteration: int,
            interval: float, width: int, colour: bool, unicode: bool
            ) -> tuple[Dashboard, list[tuple[str, Optional[float], str]]]:
    """Collect once per refresh and retain the statistics above the charts."""
    m.interval = interval
    while True:
        try:
            m.event(journal.events.get_nowait())
        except queue.Empty:
            break
    try:
        data = api(base, '/api/ps')
        models = data.get('models')
        if not isinstance(models, list):
            raise ValueError('invalid model list')
        available = True
    except (OSError, ValueError, urllib.error.URLError):
        models, available = [], False
    try:
        version = str(api(base, '/api/version').get('version') or 'Unknown') if available else 'Unknown'
    except (OSError, ValueError, urllib.error.URLError):
        version = 'Unknown'
    now = time.monotonic()
    active = [(k, r) for k, r in m.requests.items() if r['state'] in ('prompt', 'generating')]
    # A context estimate is derived from a request, not from /api/ps. Only infer
    # a model association if exactly one model is loaded and its capacity matches.
    fresh_requests = [
        r for _, r in active
        if r['state'] == 'generating'
        and now - r.get('last', 0) < max(15, interval * 3)
        and isinstance(r.get('current'), (int, float))
    ]
    current = sum(r['current'] for r in fresh_requests) if fresh_requests and available and models else None
    model = models[0] if available and len(models) == 1 and isinstance(models[0], dict) else None
    key = (model.get('name'), model.get('digest'), model.get('context_length'), m.invocation) if model else None
    if key != m.context_model:
        if m.context_model is not None and (key is None or key[:3] != m.context_model[:3]):
            m.context_model_since = now
        m.context_model = key
    live_context, context_stale, candidates = m._select_context(
        key if journal.status == 'following' else None,
        m.context_model_since, m.chart_since)
    m.last_context = live_context
    estimates = [(r, r['context'], r['capacity']) for r in candidates]
    context_percent = (100. * live_context[0] / live_context[1]
                       if live_context is not None else None)
    # Correct retained context at source time, preserving each model boundary.
    m.context_boundaries[now] = (key, m.context_model_since, journal.status == 'following')
    previous = m.history_times[0] if m.history_times else now
    ordered = iter(sorted(m.evidence.values(), key=lambda item: (
        m._monotonic_stamp(item), str(item.get('__CURSOR', '')))))
    upcoming = next(ordered, None)
    m.requests.clear()
    m.invocation = ''
    m.prefill_windows.clear()
    for index, stamp in enumerate(m.history_times):
        while upcoming is not None and m._monotonic_stamp(upcoming) <= stamp:
            m._apply_event(upcoming)
            upcoming = next(ordered, None)
        boundary = m.context_boundaries.get(stamp)
        value, held = None, False
        if boundary:
            position, held, _ = m._select_context(
                boundary[0] if boundary[2] else None, boundary[1], previous)
            if position is not None:
                value = 100. * position[0] / position[1]
        decode, _, _, prefill, dh, ph = m.history[index]
        m.history[index] = (decode, value, held, prefill, dh, ph)
        previous = stamp
    m._replay(now)
    if not available:
        state = 'Ollama unavailable'
    elif not models:
        state = 'Loading model' if now < m.loading_until else 'No model loaded'
    elif any(r['state'] == 'generating' and now - r.get('last', 0) < max(15, interval * 3) for _, r in active):
        state = 'Generating'
    elif any(r['state'] == 'generating' for _, r in active):
        state = 'Generation quiet; possible stall'
    elif any(r['state'] == 'prompt' for _, r in active):
        state = 'Processing prompt'
    else:
        state = 'Activity unknown' if journal.status != 'following' or not m.requests else 'Idle / activity unknown'
    d = Dashboard(width, colour, unicode)
    d.header(socket.gethostname(), dt.datetime.now().strftime('%H:%M:%S'),
             f'Ollama {version} | {base} | Refresh {interval:g}s | Sample {iteration}')
    state_role = 'green' if state == 'Generating' else 'red' if not available else 'amber' if 'unknown' in state.lower() or 'stall' in state else 'blue'
    d.text(f'{"ONLINE" if available else "OFFLINE"}  /  {state}', state_role)
    d.section('LOADED MODELS', f'{len(models)} loaded')
    if not models:
        d.text('No model loaded' if available else 'Model information unavailable', 'muted')
    for model in models:
        if not isinstance(model, dict):
            continue
        total, gpu = model.get('size'), model.get('size_vram')
        allocation = f'{100 * gpu / total:.0f}% GPU / {100 * max(0, total-gpu) / total:.0f}% CPU' if isinstance(total, (int, float)) and total > 0 and isinstance(gpu, (int, float)) else 'N/A'
        details = model.get('details') or {}
        capacity = model.get('context_length')
        capacity_text = f'{capacity:,} tokens' if isinstance(capacity, int) else 'N/A'
        d.text(model.get('name', 'Unknown'), 'blue')
        d.fields([('Quant.', details.get('quantization_level', 'N/A')), ('Loaded', size(total)), ('Allocation', allocation)])
        used_text = 'Unknown'
        used_label = 'Used'
        if key is not None and m.last_context is not None:
            used, cap = m.last_context
            used_text = f'~{used:,} ({100. * used / cap:.2f}%)'
            if context_stale:
                used_label = 'Last used'
        d.fields([('Context', capacity_text), (used_label, used_text), ('Keep-alive', expiry(model.get('expires_at')))])
    d.section('INFERENCE', f'Journal: {journal.status}')
    shown = active or sorted(m.requests.items(), key=lambda x: x[1]['updated'], reverse=True)[:1]
    fmt = lambda x: f'{x:.1f} t/s' if isinstance(x, (int, float)) else 'N/A'
    if not shown:
        d.rates([('CURRENT', 'N/A', 'muted'), ('60s OBSERVED', 'N/A', 'muted'), ('REQUEST AVG', 'N/A', 'muted'), ('PEAK', fmt(m.peak), 'blue')])
        d.text('Waiting for a generation request in the Ollama journal.', 'muted')
    for (stream, slot, task), req in shown:
        age = max(0., now - req.get('last', now)) if 'last' in req else None
        fresh = req['state'] == 'generating' and age is not None and age < max(15, interval * 3)
        samples = req['samples']
        while len(samples) > 1 and samples[1][0] < now - 60:
            samples.popleft()
        rolling = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0]) if len(samples) > 1 and samples[-1][0] > samples[0][0] and samples[-1][0] >= now - 60 else None
        label = 'live' if fresh else 'stale / completed' if req.get('current') is not None else req['state']
        d.text(f'Runner {stream[-8:]}  /  Slot {slot}  /  Task {task}  /  {req["state"]} ({label})', 'muted')
        d.rates([('CURRENT' if fresh else 'LAST RATE', fmt(req.get('current')), 'green' if fresh else 'muted'),
                 ('60s OBSERVED', fmt(rolling), 'blue'), ('REQUEST AVG', fmt(req.get('average')), 'normal'), ('PEAK', fmt(m.peak), 'blue')])
        tokens = req.get('tokens')
        d.fields([('Tokens', f'{tokens:,}' if isinstance(tokens, int) else 'N/A'),
                  ('Duration', duration(now - req["start"]) if req.get("start") and req["state"] != "complete" else "N/A")])
        d.text('PREFILL / PROMPT EVALUATION', 'heading')
        live = req['state'] == 'prompt' and now - req.get('prefill_last', -math.inf) < max(15, interval * 3)
        d.rates([('LIVE EST.', fmt(req.get('prefill_live') if live else None), 'amber'),
                 ('REPORTED AVG', fmt(req.get('prompt_rate')), 'normal'),
                 ('PEAK OBSERVED', fmt(m.prefill_peak), 'blue')])
        prompt_tokens = req.get('prompt_evaluated')
        prompt_seconds = req.get('prompt_seconds')
        processed = req.get('context')
        d.fields([('Evaluated', f'{prompt_tokens:,}' if prompt_tokens is not None else 'N/A'),
                  ('Prefill time', f'{prompt_seconds:.2f}s' if prompt_seconds is not None else 'N/A'),
                  ('Prompt position', f'{processed:,}' if processed is not None else 'N/A')])
        attribution = 'Single-model context inferred' if key is not None and any(req is r and cap == key[2] for r, _, cap in estimates) else 'Model attribution unknown'
        d.text(f'Last generation: {duration(age) + " ago" if age is not None else "N/A"} | {attribution}', 'muted')
        if req.get('capacity') and req.get('context') is not None:
            context = m._context_used(req)
            d.meter('Request context', 100 * context / req['capacity'], f'{context:,} / {req["capacity"]:,} (estimate)')
    # Every chart sample shares the same refresh time; missing rates remain unknown.
    decode, prefill, decode_held, prefill_held = m.chart_rates(now, available, bool(models), journal.status == 'following')
    m.history.append((decode, context_percent, context_stale, prefill, decode_held, prefill_held))
    m.history_times.append(now)
    m.reconstruct_prefill()
    return d, m.resources()


def draw(m: Monitor, panel: Dashboard,
         resources: list[tuple[str, Optional[float], str]],
         height: Optional[int]) -> list[str]:
    """Redraw history and controls without collecting another sample."""
    d = Dashboard(panel.width, panel.colour, panel.unicode)
    d.lines.extend(panel.lines)
    d.history_charts(m.history, m.interval, m.locf, m.stale_after,
                     [stamp in m.reconstructed for stamp in m.history_times],
                     show_legend=m.show_legend)
    shared = any(label.startswith('AMD') for label, _, _ in resources)
    warning = 'AMD memory may share RAM; do not add totals' if shared else ''
    d.section('SYSTEM RESOURCES', warning)
    for label, value, detail in resources:
        d.meter(label, value, detail)
    if shared and len('SYSTEM RESOURCES') + len(warning) + 4 > d.width:
        d.text(warning, 'muted')
    return d.finish(height)


def main() -> int:
    """Run the dashboard and restore terminal state on exit."""
    parser = argparse.ArgumentParser(
        description='Read-only Ollama terminal monitor',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""\
            DASHBOARD OUTPUT

            Header
              Hostname, local time, Ollama version, API address, refresh interval
              and sample number. ONLINE/OFFLINE indicates API reachability.
              Activity is inferred from journal events; quiet generation may
              indicate a stall, but does not prove one.

            LOADED MODELS
              Quant.       Model quantisation.
              Loaded       Reported model allocation in binary units.
              Allocation   Reported GPU/CPU allocation split.
              Context      Configured context capacity in tokens.
              Used         Estimated occupied context, not a direct KV-cache
                           measurement. Last used is a retained estimate.
              Keep-alive   Time remaining until reported model expiry.

            INFERENCE
              Journal      Status of the local Ollama journal follower.
              Runner/Slot/Task identify the request being monitored.
              CURRENT      Latest generation rate when sufficiently recent.
              LAST RATE    Last reported generation rate, when not current.
              60s OBSERVED Generation rate calculated from recent token counters.
              REQUEST AVG  Reported average generation rate for the request.
              PEAK         Highest observed generation rate since reset.
              Tokens       Reported generated token count.
              Duration     Elapsed time for an active request with a known start.
              All throughput rates are expressed in tokens per second (t/s).

            PREFILL / PROMPT EVALUATION
              Prefill is the processing of input tokens before generation.
              LIVE EST.     Rate estimated from incremental prompt counters.
              REPORTED AVG  Average rate reported by Ollama for prompt evaluation.
              PEAK OBSERVED Highest recorded prefill rate since reset.
              Evaluated     Number of prompt tokens reported as evaluated.
              Prefill time  Reported prompt evaluation duration.
              Prompt position  Latest attributable occupancy estimate, including cache.
              Request context  Estimated occupied tokens from cache, progress and generation deltas.
              Model attribution is inferred only when a suitable single loaded
              model can be identified; otherwise it is reported as unknown.

            HISTORY
              Each column represents one refresh sample, oldest on the left.
              Up to 60 samples are retained; fewer may fit on narrow terminals.
              Generation rate and Prefill rate use separate automatic scales,
              shown at the right of their rows. Context usage uses an adaptive
              percentage scale, displayed below the charts, to reveal small
              changes. The right-hand context value is the latest known estimate.
              A taller bar represents a larger value on that row's scale.

            CHART LEGEND
              Bright green   Observed generation
              Bright yellow  Observed prefill
              Purple         Reconstructed prefill average
              Bright blue    Fresh telemetry-derived context estimate
              Dim green      Held generation (LOCF)
              Dim yellow     Held prefill (LOCF)
              Dim blue       Estimated context (LOCF)
              _              Known zero on a zero-based chart scale
              ?              Unknown sample; no usable value is available
              ~              Estimate prefix or monochrome held value
              [ ]            Unfilled history (spaces before the first sample)
              r              Reconstructed prefill in monochrome output

              In ASCII output, .:-=+*#@ represent increasing bar heights.
              Unicode terminals use block characters. Without colour, held
              values use ~ and reconstructed prefill uses r instead of bars.
              A tilde before the model's Used figure denotes an estimate;
              before the history context percentage it denotes a retained or
              no-longer-current estimate.

            LOCF (LAST OBSERVATION CARRIED FORWARD)
              Ollama journal events do not necessarily arrive at every refresh.
              LOCF retains the most recent usable value when a new observation
              is missing. Dimmed bars distinguish these values from observations.
              A carried-forward value is not a new measurement and may no longer
              represent the actual rate or context occupancy.

              Throughput LOCF is enabled by default, with an unlimited hold age.
              --stale-after limits throughput holding in seconds; --no-locf
              or L hides held throughput samples. Known idle/phase boundaries
              and unavailable telemetry can prevent holding. Context retention
              is separate: it is not disabled by --no-locf or limited by
              --stale-after. The retained model context is cleared when the
              model association changes or is lost.

            WHY QUESTION MARKS APPEAR
              ? means unknown, not zero. OLMON does not invent a measurement
              when it has insufficient telemetry. This can occur at startup,
              before the first rate observation, during prompt evaluation,
              after a throughput hold expires, when LOCF is disabled, or when
              the API or journal is unavailable. Context may also be unknown
              when no suitable request context has been observed.

              Ollama may report prompt evaluation timing only after generation
              completes. When a reported average can be matched to an observed
              prompt start and a valid time window, OLMON retrospectively fills
              unknown or held prefill samples with purple bars. These are
              reconstructed averages, not instantaneous measurements. Some
              question marks may therefore disappear later; others may remain.
              N/A in numerical fields likewise means a value is unavailable.

            SYSTEM RESOURCES
              CPU          System CPU utilisation.
              System RAM   Used and total system memory.
              GPU          Available AMD/NVIDIA utilisation and temperature.
              GPU memory   Used and total reported GPU memory.
              AMD GPU memory may share system RAM; do not add the totals.
              Resource readings and journal telemetry are local to the machine
              running OLMON, even when --host points to a remote Ollama API.

            INTERACTIVE KEYBOARD CONTROLS
              Q       Quit OLMON
              R       Reset accumulated observations and history
              L       Toggle throughput LOCF
              H       Toggle the history chart legend
              Ctrl+C  Exit OLMON

            EXAMPLES
              olmon.py
              olmon.py -i 2 -n 20
              olmon.py --host zen:11434
              olmon.py --no-legend
              olmon.py --no-locf
              olmon.py --stale-after 30
        """)
    )
    parser.add_argument('-i', '--interval', type=positive, default=5., help='refresh interval in seconds (default: 5)')
    parser.add_argument('-n', '--iterations', type=count, help='number of display iterations')
    parser.add_argument('--host', default=address(), help='Ollama address (default: OLLAMA_HOST, service configuration, then localhost)')
    parser.add_argument('--stale-after', type=positive, default=math.inf, help='maximum chart hold age in seconds (default: unlimited)')
    parser.add_argument('--no-locf', action='store_true', help='hide carried-forward throughput chart samples')
    parser.add_argument('--no-legend', action='store_true', help='hide the history chart legend')
    args = parser.parse_args()
    base = url_for(args.host)
    if not re.match(r'^https?://[^/\s]+$', base):
        parser.error('--host must be an HTTP(S) address, optionally including a port')
    journal = Journal()
    monitor = Monitor(args.stale_after, locf=not args.no_locf,
                      show_legend=not args.no_legend)
    interactive = sys.stdout.isatty()
    input_tty = sys.stdin.isatty()
    old = None
    stop = False
    def finish(_signum: int, _frame: Any) -> None:
        nonlocal stop
        stop = True
    old_term = signal.signal(signal.SIGTERM, finish)
    try:
        if input_tty:
            old = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())
        if interactive:
            sys.stdout.write('\x1b[?1049h\x1b[?25l')

        def refresh_display() -> None:
            """Display the latest readings using the selected chart settings."""
            lines = draw(monitor, panel, resources, height)
            if interactive:
                sys.stdout.write('\x1b[H' + '\n'.join('\x1b[2K' + line for line in lines) + '\x1b[J')
            else:
                sys.stdout.write('\n'.join(lines) + '\n\n')
            sys.stdout.flush()

        iteration = 0
        while not stop:
            iteration += 1
            dimensions = shutil.get_terminal_size((88, 24))
            colour = interactive and 'NO_COLOR' not in os.environ and os.environ.get('TERM') != 'dumb'
            encoding = sys.stdout.encoding or ''
            unicode = interactive and 'utf' in encoding.lower()
            height = dimensions.lines if interactive else None
            panel, resources = collect(
                monitor, journal, base, iteration, args.interval,
                max(1, dimensions.columns - 1) if interactive else 88,
                colour, unicode)
            refresh_display()
            if args.iterations and iteration >= args.iterations:
                break
            deadline = time.monotonic() + args.interval
            while not stop and time.monotonic() < deadline:
                wait = min(0.2, max(0, deadline - time.monotonic()))
                if input_tty and select.select([sys.stdin], [], [], wait)[0]:
                    key = os.read(sys.stdin.fileno(), 1).decode(errors='ignore').lower()
                    if key == 'q':
                        stop = True
                    elif key == 'r':
                        monitor.reset()
                        break
                    elif key == 'l':
                        monitor.locf = not monitor.locf
                        refresh_display()
                    elif key == 'h':
                        monitor.show_legend = not monitor.show_legend
                        refresh_display()
                elif not input_tty:
                    time.sleep(wait)
    except KeyboardInterrupt:
        pass
    finally:
        journal.close()
        if old is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        if interactive:
            sys.stdout.write('\x1b[?25h\x1b[?1049l')
            sys.stdout.flush()
        signal.signal(signal.SIGTERM, old_term)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
