"""Worst-case scaling probe for the historical-correction loop.

The `chart_rates` "prompt activity since" check uses `any(... for record in
self.evidence.values())`, which short-circuits on the first matching record
but does a FULL O(E) scan when no record in the window matches. By seeding
only non-matching evidence (idle keep-alive + gen, as in 'idle' mode) and
adding one non-matching record each cycle (to bump the evidence revision so
the correction loop fires), we isolate the O(H*E) worst case and measure how
cycle time grows with history H at a fixed evidence count E.
"""
from __future__ import annotations

import random
import time

import olmon_telemetry_bench as B


def worst_case_cycle(eng, reps: int = 3) -> float:
    """Return p50 cycle time (s) with the correction loop forced to fire."""
    ts = []
    for r in range(reps):
        # Non-matching, recent-past record: bumps revision -> correction loop
        # runs over all H history samples, each full-scanning E evidence.
        eng.event(B.make_record(random.Random(500_000 + r),
                                int((time.monotonic() - 0.5) * 1e6),
                                'idle', 500_000 + r), replay=False)
        t0 = time.perf_counter()
        eng.snapshot(r)
        ts.append(time.perf_counter() - t0)
    ts.sort()
    return ts[len(ts) // 2]


if __name__ == '__main__':
    E = 2000
    print(f'Worst-case full-scan cycle time (E={E} non-matching evidence, '
          f'correction loop forced)')
    print('-' * 56)
    for H in (2000, 4000, 8000, 16000):
        eng = B.seed_engine(H, E, 'idle', online=True)
        eng.snapshot(0)          # pay initial replay/settle once
        med = worst_case_cycle(eng, reps=3)
        print(f'  H={H:>6}  cycle p50 = {med*1000:9.1f} ms   '
              f'(H*E = {H*E:>9})')
