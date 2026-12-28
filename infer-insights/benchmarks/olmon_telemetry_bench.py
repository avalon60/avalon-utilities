"""Isolated, repeatable benchmark for OLMON telemetry per-cycle cost.

Purpose
-------
Measure how long one telemetry collection cycle (`TelemetryEngine.snapshot`)
takes as retained *history samples* (H) and *journal evidence records* (E)
grow, attribute the cost to the individual stages, and rank the bottlenecks
empirically. The goal is to identify the smallest reliable change that sustains
a 5 s sampling cadence over seven days of history.

Isolation
---------
No live service, no network, no `journalctl`, no `nvidia-smi`, no GPU. The
external seams (`Journal`, `get_models`, `get_version`, `ResourceCollector`)
are stubbed exactly like `tests/conftest.py`, and `src/` is forced to the front
of `sys.path` so the package resolves correctly. Production code is not
modified and the live service is not touched.

Run (from anywhere, using the project's venv):
    .venv/bin/python benchmarks/olmon_telemetry_bench.py --smoke
    .venv/bin/python benchmarks/olmon_telemetry_bench.py --matrix
    .venv/bin/python benchmarks/olmon_telemetry_bench.py \\
        --history 120960 --evidence 20000 --mode active --reps 20 --profile
    .venv/bin/python benchmarks/olmon_telemetry_bench.py --concurrency \\
        --history 120960 --evidence 20000 --mode active
"""
from __future__ import annotations

import argparse
import cProfile
import io
import os
import pstats
import random
import resource
import statistics
import sys
import threading
import time
from typing import Any, Optional

# --- Resolve the real package regardless of CWD (see tests/conftest.py) -----
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_REPO_ROOT, 'src')
while _SRC in sys.path:
    sys.path.remove(_SRC)
sys.path.insert(0, _SRC)

import olmon  # noqa: E402
import olmon.core.telemetry as telemetry  # noqa: E402
import olmon.core.models as models  # noqa: E402

INTERVAL = 5.0
RETENTION_7D = 7 * 86400.0

MODELS = [{
    'name': 'llama3:8b', 'size': 4_000_000_000, 'size_vram': 4_000_000_000,
    'context_length': 8192, 'details': {'quantization_level': 'Q4_K_M'},
    'expires_at': '2099-01-01T00:00:00Z',
}]


class StubJournal:
    """Deterministic journal stand-in; returns a scripted batch per drain."""

    def __init__(self, batches: Optional[list[list[dict[str, Any]]]] = None) -> None:
        self.status = 'following'
        self._batches = list(batches or [])
        self.closed = False

    def drain(self) -> list[dict[str, Any]]:
        if self._batches:
            return self._batches.pop(0)
        return []

    def close(self) -> None:
        self.closed = True


class StubResources:
    def read_all(self):
        return ([models.ResourceReading('CPU', 12.5, '', 'cpu')], False)


def install_stubs(online: bool = True,
                  journal: Optional[StubJournal] = None) -> None:
    """Point the telemetry module's external seams at deterministic fakes."""
    telemetry.Journal = lambda: journal or StubJournal()  # type: ignore[misc]
    telemetry.get_models = ((lambda base: (MODELS, True)) if online
                            else (lambda base: ([], False)))  # type: ignore[assignment]
    telemetry.get_version = ((lambda base, available=True: '0.9.0') if online
                             else (lambda base, available=True: 'Unknown'))  # type: ignore[assignment]
    telemetry.ResourceCollector = StubResources  # type: ignore[misc]


BOOT_ID = open('/proc/sys/kernel/random/boot_id').read().strip().replace('-', '').lower()
INVOKE = 'bench-invocation'

# Realistic Ollama runner message bodies so `_apply_event`'s regex branches run.
GEN_MSG = 'llama server id 1 | task 2 n_gen = {} , tg = {} t/s , tg_3s = {}'
PROMPT_MSG = 'slot 0 | new prompt, n_ctx_slot = 8192 ... task.n_tokens = {}'
PREFILL_MSG = ('slot 0 | prompt processing, n_tokens = {}, progress = {:.2f}, '
               't = {:.3f} s / {:.1f} tokens per second')
PROCESS_MSG = 'processing task, id 1 | task 2'
STOP_MSG = 'llama server id 1 | task 2 stop processing'
IDLE_MSG = 'slot 0 | idle keep-alive tick'


def make_record(rng: random.Random, ts_ns: int, kind: str, seq: int) -> dict[str, Any]:
    """Build one synthetic journal record of the given message kind."""
    if kind == 'gen':
        message = GEN_MSG.format(seq % 400 + 10, round(rng.uniform(10, 60), 1),
                                 round(rng.uniform(10, 60), 1))
    elif kind == 'prompt':
        message = PROMPT_MSG.format(rng.randint(512, 8192))
    elif kind == 'prefill':
        message = PREFILL_MSG.format(rng.randint(64, 8192), rng.uniform(0.1, 0.9),
                                     round(rng.uniform(0.05, 0.5), 3),
                                     rng.uniform(1500, 4000))
    elif kind == 'process':
        message = PROCESS_MSG
    elif kind == 'stop':
        message = STOP_MSG
    else:  # idle
        message = IDLE_MSG
    return {
        'MESSAGE': message,
        '_STREAM_ID': f's{seq % 3}',
        '_BOOT_ID': BOOT_ID,
        '_SYSTEMD_INVOCATION_ID': INVOKE,
        '__MONOTONIC_TIMESTAMP': str(ts_ns),
    }


def seed_engine(h_samples: int, e_records: int, mode: str, online: bool = True,
                window: float = RETENTION_7D) -> "telemetry.TelemetryEngine":
    """Build an engine pre-loaded with H history samples and E evidence records.

    Args:
        h_samples: Number of retained history samples to seed.
        e_records: Number of journal evidence records to seed.
        mode: 'idle' (mostly keep-alive lines), 'active' (prompt/gen mix) or
            'delayed' (records stamped well in the past).
        online: Whether the stub reports a loaded model.
        window: Time span (seconds) covered by the seeded history.
    """
    install_stubs(online=online)
    eng = telemetry.TelemetryEngine(
        'http://127.0.0.1:11434', INTERVAL, stale_after=float('inf'),
        locf=True, show_legend=False, retention_seconds=RETENTION_7D)
    rng = random.Random(1234)
    now = time.monotonic()

    if e_records > 0:
        if mode == 'delayed':
            stamps = [now - window * (e_records - i) / max(1, e_records)
                      for i in range(e_records)]
        else:
            span = min(300.0, window)
            stamps = [now - span + span * i / max(1, e_records) for i in range(e_records)]
        kinds = (['idle', 'idle', 'idle', 'gen'] if mode == 'idle'
                 else (['prompt', 'gen', 'gen', 'prefill', 'process', 'stop']
                       if mode == 'active' else ['prompt', 'gen', 'prefill']))
        for i, ts in enumerate(stamps):
            eng.event(make_record(rng, int(ts * 1e6), kinds[i % len(kinds)], i),
                      replay=False)

    if h_samples > 0:
        span = window if h_samples > 1 else 1.0
        # snapshot() stores a 5-tuple: (available, models, journal_ok, key, ctx_since)
        key = (MODELS[0]['name'], MODELS[0].get('digest'), MODELS[0]['context_length'],
               INVOKE) if online else None
        boundary = (True, bool(MODELS), True, key, 0.0) if online else (False, False, True, None, 0.0)
        samples = []
        for i in range(h_samples):
            ts = now - span + span * i / max(1, h_samples)
            active = (mode == 'active') and (i % 7 < 2)
            gen = round(rng.uniform(15, 45), 2) if active else (0.0 if online else None)
            gq = (models.Quality.OBSERVED.value if active
                  else (models.Quality.ZERO.value if online else models.Quality.UNKNOWN.value))
            prefill = round(rng.uniform(1500, 4000), 1) if (active and i % 9 == 0) else (
                0.0 if online else None)
            pq = (models.Quality.OBSERVED.value if prefill
                  else (models.Quality.ZERO.value if online else models.Quality.UNKNOWN.value))
            ctx = round(rng.uniform(5, 90), 1) if active else None
            cq = models.Quality.CALCULATED.value if ctx else models.Quality.UNKNOWN.value
            samples.append(models.ThroughputSample(
                ts, gen, gq, prefill, pq, ctx, cq, wall_ms=int(ts * 1000)))
            eng.sample_boundaries[ts] = boundary
        for s in samples:
            eng.history.append(s)
    return eng


def percentiles(xs: list[float]) -> dict[str, float]:
    xs = sorted(xs)
    if not xs:
        return {'n': 0, 'mean': float('nan'), 'p50': float('nan'),
                'p95': float('nan'), 'max': float('nan')}
    idx95 = min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))
    return {'n': len(xs), 'mean': statistics.fmean(xs), 'p50': statistics.median(xs),
            'p95': xs[idx95], 'max': xs[-1]}


def measure_snapshot(eng: "telemetry.TelemetryEngine", reps: int, mode: str) -> dict[str, Any]:
    """Time `reps` snapshot() cycles the way service.py::_run drives them."""
    batch = (['gen', 'prefill'] if mode == 'active'
             else (['gen', 'prompt', 'gen'] if mode == 'delayed' else []))
    timings: list[float] = []
    for r in range(reps):
        for k in batch:
            # Stamp in the RECENT PAST: event() drops future stamps (stamp >
            # time.monotonic()), which would skip the historical-correction
            # pass that is the performance hotspot we are measuring.
            eng.event(make_record(random.Random(10_000 + r),
                                  int((time.monotonic() - 0.5) * 1e6),
                                  k, 10_000 + r), replay=False)
        t0 = time.perf_counter()
        eng.snapshot(r)
        timings.append(time.perf_counter() - t0)
    return percentiles(timings)


def profile_snapshot(eng: "telemetry.TelemetryEngine", mode: str, top: int = 20) -> str:
    """Run one snapshot() under cProfile and return a per-function table.

    Shows call counts, which is how the O(H*E) evidence scan would reveal
    itself (chart_rates / re.search called far more than once).
    """
    if mode != 'idle':
        eng.event(make_record(random.Random(1), int(time.monotonic() * 1e6),
                              'gen', 999_999), replay=False)
    prof = cProfile.Profile()
    prof.runcall(eng.snapshot, 999_998)
    stream = pstats.Stats(prof)
    stream.strip_dirs().sort_stats('tottime')
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        stream.print_stats(top)
    return buf.getvalue()


def branch_probe(eng: "telemetry.TelemetryEngine", mode: str) -> dict[str, Any]:
    """Instrument key instance methods to measure per-stage cost and counts.

    Wraps instance methods (not the class, not production code) with timers so
    we can attribute wall time to: _replay, _apply_event, chart_rates,
    reconstruct_prefill, HistoryBuffer.items, _select_context, _context_scale.
    """
    stages: dict[str, list[float]] = {}
    counts: dict[str, int] = {}

    def wrap(name: str, obj: Any) -> None:
        orig = getattr(obj, name)
        def wrapper(*a, **k):
            t0 = time.perf_counter()
            r = orig(*a, **k)
            stages.setdefault(name, []).append(time.perf_counter() - t0)
            counts[name] = counts.get(name, 0) + 1
            return r
        setattr(obj, name, wrapper)

    wrap('_replay', eng)
    wrap('_apply_event', eng)
    wrap('chart_rates', eng)
    wrap('reconstruct_prefill', eng)
    wrap('_select_context', eng)
    wrap('_context_scale', eng)
    wrap('items', eng.history)

    if mode != 'idle':
        eng.event(make_record(random.Random(1), int(time.monotonic() * 1e6),
                              'gen', 888_888), replay=False)
    t0 = time.perf_counter()
    eng.snapshot(777_777)
    total = time.perf_counter() - t0

    def agg(xs):
        if not xs:
            return '0'
        return f'n={len(xs)} sum={sum(xs)*1000:.1f}ms'
    report = {'total_snapshot_ms': total * 1000,
              'evidence': len(eng.evidence), 'history': len(eng.history)}
    for name in ('_replay', '_apply_event', 'chart_rates', 'reconstruct_prefill',
                 '_select_context', '_context_scale', 'items'):
        report[name] = f'{agg(stages.get(name, []))}  calls={counts.get(name, 0)}'
    return report


def peak_rss_mb() -> float:
    """Peak resident set size for this process, in MiB (Linux)."""
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return ru.ru_maxrss / 1024.0  # ru_maxrss is KiB on Linux


def lock_contention(eng: "telemetry.TelemetryEngine", reader_reps: int = 25,
                    collector_cycles: int = 40, mode: str = 'active',
                    history_limit: int = 15) -> dict[str, Any]:
    """Measure how long a dashboard history request waits behind a slow cycle.

    Mirrors `service.py::_run`: the collector holds `engine._lock` for the whole
    `snapshot()` call, and a reader (like `history_dicts`) must acquire that same
    lock. Returns reader wall-time percentiles while the collector is running.
    """
    stop = threading.Event()
    batch = ['gen', 'prefill'] if mode == 'active' else []
    cycle_times: list[float] = []
    cycle_lock = threading.Lock()

    def collector() -> None:
        i = 0
        while not stop.is_set():
            for k in batch:
                # Recent-past stamp so event() accepts the record and the
                # historical-correction pass (the hotspot) actually fires.
                eng.event(make_record(random.Random(100_000 + i),
                                      int((time.monotonic() - 0.5) * 1e6),
                                      k, 100_000 + i),
                          replay=False)
            t0 = time.perf_counter()
            with eng._lock:
                eng.snapshot(i)
            dt = time.perf_counter() - t0
            with cycle_lock:
                cycle_times.append(dt)
            if len(cycle_times) >= collector_cycles:
                break
            time.sleep(0.001)

    th = threading.Thread(target=collector, daemon=True)
    th.start()

    reader_times: list[float] = []
    for _ in range(reader_reps):
        time.sleep(0.05)  # sample frequently so reads land mid-cycle
        t0 = time.perf_counter()
        with eng._lock:
            # Mirror service.py::history_dicts (engine has no such method).
            items = eng.history.items()
            if history_limit is not None and history_limit < len(items):
                items = items[-history_limit:]
            _ = [models.Snapshot._sample_dict(s) for s in items]
        reader_times.append(time.perf_counter() - t0)
    stop.set()
    th.join(timeout=5)
    return {
        'reader_wait': percentiles(reader_times),
        'collector_cycle': percentiles(cycle_times),
    }


def run_point(h: int, e: int, mode: str, reps: int, online: bool,
              profile: bool, quiet: bool) -> dict[str, Any]:
    gc0 = gc_count()
    eng = seed_engine(h, e, mode, online=online)
    # Settle: one snapshot so first-run effects (initial replay) are paid once.
    eng.snapshot(0)
    result = {'history': h, 'evidence': e, 'mode': mode, 'online': online,
              'seed_gc': gc0, 'peak_rss_mb': peak_rss_mb()}
    result['snapshot'] = measure_snapshot(eng, reps, mode)
    if profile:
        eng2 = seed_engine(h, e, mode, online=online)
        eng2.snapshot(0)
        result['profile'] = profile_snapshot(eng2, mode)
    return result


def gc_count() -> int:
    import gc as _gc
    return _gc.get_count()[0]


def _print_point(result: dict[str, Any]) -> None:
    s = result['snapshot']
    print(f"  H={result['history']:>7}  E={result['evidence']:>6}  "
          f"mode={result['mode']:<7} online={str(result['online']):<5} "
          f"peakRSS={result['peak_rss_mb']:>7.1f} MiB")
    print(f"    snapshot()  n={s['n']}  p50={s['p50']*1000:9.1f} ms  "
          f"p95={s['p95']*1000:9.1f} ms  max={s['max']*1000:9.1f} ms")
    if 'profile' in result:
        print('    --- cProfile top (by tottime) ---')
        for line in result['profile'].splitlines():
            print('    ' + line)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--history', type=int, default=120960, help='history samples H')
    ap.add_argument('--evidence', type=int, default=20000, help='evidence records E')
    ap.add_argument('--mode', choices=['idle', 'active', 'delayed'], default='active')
    ap.add_argument('--reps', type=int, default=15)
    ap.add_argument('--offline', action='store_true', help='stub reports no model')
    ap.add_argument('--profile', action='store_true', help='run cProfile breakdown')
    ap.add_argument('--concurrency', action='store_true',
                    help='measure dashboard history wait under a live collector')
    ap.add_argument('--probe', action='store_true',
                    help='attribute per-stage wall time and call counts')
    ap.add_argument('--smoke', action='store_true', help='tiny fast self-test')
    ap.add_argument('--matrix', action='store_true',
                    help='run the fresh/6h/1d/7d x idle/active matrix')
    args = ap.parse_args(argv)

    print(f'OLMON {olmon.__version__} from {olmon.__file__}')
    print(f'interval={INTERVAL}s retention={RETENTION_7D:.0f}s (7d)  '
          f'python={sys.version.split()[0]}')
    print('=' * 78)

    if args.smoke:
        r = run_point(h=60, e=200, mode='active', reps=5, online=True,
                      profile=False, quiet=True)
        _print_point(r)
        print('smoke OK')
        return 0

    if args.matrix:
        reps = max(3, args.reps // 3)
        matrix = [
            # (history samples, evidence records, label)
            (12, 12, 'fresh'),                      # ~1 minute of history
            (720, 1500, '6h'),                      # ~6 hours, ~1500 records
            (10800, 12000, '1d'),                   # ~1 day, ~12000 records
            (120960, 20000, '7d'),                  # 7 days, 20000 records (cap)
        ]
        for h, e, label in matrix:
            print(f'--- {label} (H={h}, E={e}) ---')
            for mode in ('idle', 'active'):
                r = run_point(h=h, e=e, mode=mode, reps=reps, online=True,
                              profile=False, quiet=True)
                _print_point(r)
        # One full profile at the 7d/active point for stage attribution.
        print('--- 7d active: cProfile stage attribution ---')
        r = run_point(h=120960, e=20000, mode='active', reps=3, online=True,
                      profile=True, quiet=True)
        _print_point(r)
        return 0

    r = run_point(h=args.history, e=args.evidence, mode=args.mode, reps=args.reps,
                  online=not args.offline, profile=args.profile, quiet=True)
    _print_point(r)

    if args.probe:
        eng = seed_engine(args.history, args.evidence, args.mode,
                          online=not args.offline)
        eng.snapshot(0)
        rep = branch_probe(eng, args.mode)
        print('-' * 78)
        print(f"stage probe ({args.mode})  H={rep['history']} E={rep['evidence']}  "
              f"total={rep['total_snapshot_ms']:.1f} ms")
        for k in ('_replay', '_apply_event', 'chart_rates', 'reconstruct_prefill',
                  '_select_context', '_context_scale', 'items'):
            print(f'  {k:<20} {rep[k]}')

    if args.concurrency:
        eng = seed_engine(args.history, args.evidence, args.mode,
                          online=not args.offline)
        eng.snapshot(0)
        res = lock_contention(eng, reader_reps=25, collector_cycles=40,
                              mode=args.mode, history_limit=15)
        rw, cc = res['reader_wait'], res['collector_cycle']
        print('-' * 78)
        print(f'lock contention (history limit=15, {args.mode}):')
        print(f'  collector cycle  p50={cc["p50"]*1000:9.1f} ms  '
              f'p95={cc["p95"]*1000:9.1f} ms  max={cc["max"]*1000:9.1f} ms')
        print(f'  dashboard wait   p50={rw["p50"]*1000:9.1f} ms  '
              f'p95={rw["p95"]*1000:9.1f} ms  max={rw["max"]*1000:9.1f} ms')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
