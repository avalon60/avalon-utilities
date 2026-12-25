"""Bounded lock-contention test: dashboard history wait vs collector cycle.

Drives a collector thread that holds engine._lock for each snapshot (as
service.py::_run does) while a reader thread times history_dicts(15). Shows
reader wait tracks the (slow) cycle time, i.e. dashboard responsiveness is
bounded by collection cost because both share one lock.
"""
from __future__ import annotations

import olmon_telemetry_bench as B


if __name__ == '__main__':
    # Active mode: evidence arrives each cycle, so the historical-correction
    # loop fires every snapshot. This is the regime that reproduces the
    # 28-39 s gap / 36.8 s dashboard wait. Scale is large enough that a single
    # cycle is seconds, so the reader is almost certainly blocked on the lock.
    h, e = 4000, 2000
    eng = B.seed_engine(h, e, 'active', online=True)
    eng.snapshot(0)
    res = B.lock_contention(eng, reader_reps=15, collector_cycles=3,
                            mode='active', history_limit=15)
    rw, cc = res['reader_wait'], res['collector_cycle']
    print(f'H={h} E={e} active (evidence each cycle)')
    print(f'collector cycle  p50={cc["p50"]*1000:9.0f} ms  '
          f'p95={cc["p95"]*1000:9.0f} ms  max={cc["max"]*1000:9.0f} ms')
    print(f'dashboard wait   p50={rw["p50"]*1000:9.0f} ms  '
          f'p95={rw["p95"]*1000:9.0f} ms  max={rw["max"]*1000:9.0f} ms')
