"""Bounded H-sweep at fixed E (delayed mode) to confirm linear-in-H growth.

With E held small (so each evidence scan is bounded), snapshot cost should grow
roughly linearly with H if the chart_rates evidence scan is O(H*E).
"""
from __future__ import annotations

import random
import time

import olmon_telemetry_bench as B


def median(h: int, e: int, reps: int = 3) -> float:
    eng = B.seed_engine(h, e, 'delayed', online=True)
    eng.snapshot(0)
    ts = []
    for r in range(reps):
        eng.event(B.make_record(random.Random(r), int(time.monotonic() * 1e6),
                                'gen', 5000 + r), replay=False)
        t0 = time.perf_counter()
        eng.snapshot(r)
        ts.append(time.perf_counter() - t0)
    ts.sort()
    return ts[len(ts) // 2]


if __name__ == '__main__':
    e = 2000  # fixed evidence count
    print(f'E fixed = {e};  H -> median snapshot (delayed)')
    for h in (3000, 6000, 12000):
        med = median(h, e)
        print(f'H={h:>6}  {med*1000:10.1f} ms   (H*E={h*e:,})')
