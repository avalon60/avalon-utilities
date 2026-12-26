"""Bounded delayed-mode scaling sweep to establish the growth exponent.

Runs several (H, E) points of 'delayed' backfilled evidence in one process and
reports per-cycle cost so the scaling with H and E can be seen. Keeps each point
small enough to finish quickly.
"""
from __future__ import annotations

import time

import olmon_telemetry_bench as B


def one(h: int, e: int, reps: int = 3) -> float:
    eng = B.seed_engine(h, e, 'delayed', online=True)
    eng.snapshot(0)  # settle
    ts = []
    for r in range(reps):
        for k in ('gen', 'prompt', 'gen'):
            import random
            B.make_record(random.Random(r), int(time.monotonic() * 1e6), k, 5000 + r)
        eng.event(B.make_record(__import__('random').Random(r),
                                int(time.monotonic() * 1e6), 'gen', 5000 + r), replay=False)
        t0 = time.perf_counter()
        eng.snapshot(r)
        ts.append(time.perf_counter() - t0)
    ts.sort()
    return ts[len(ts) // 2]


if __name__ == '__main__':
    print('H      E      median_snapshot_ms')
    for h, e in [(3000, 3000), (6000, 6000), (12000, 12000), (24000, 24000)]:
        med = one(h, e)
        print(f'{h:>6} {e:>6}   {med*1000:12.1f}')
