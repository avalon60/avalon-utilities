# OLMON dashboard update cadence — investigation findings

**Scope.** Why the OLMON 0.3.5 web dashboard stops refreshing every 5 s as telemetry
history grows (symptom: yellow dashboard, "updated 28 s ago"; a 15-sample history
request took 36.8 s), and what the smallest change is to keep a 5 s cadence with
seven days of history — measured, with production code left unchanged.

**Method.** Isolated synthetic benchmark (no network, no `journalctl`, no `nvidia-smi`,
no live service). External seams are stubbed exactly like `tests/conftest.py`; `src/`
is forced to the front of `sys.path` so the real `olmon` 0.3.5 package is measured.
Per-stage cost is attributed with `cProfile` and per-method timers. Numbers are
**measured on this host (AMD Ryzen, Python 3.13.5)** unless labelled *projection*.

---

## 1. Verdict

Two independent problems compound:

1. **Cycle cost grows with retained history, so the sample gap becomes the cycle
   time.** At 7 d of history one `snapshot()` cycle costs ~**1.08 s on this fast
   box**; on a host roughly 30× slower (inferred from the 28–39 s observed gaps)
   the same cycle is ~**30 s**, which is exactly the "updated 28 s ago" symptom.
2. **All dashboard reads share one lock with the collector, so a slow cycle blocks
   every client.** `service.py::_run` holds `engine._lock` for the entire
   `snapshot()` call; `history_dicts` / `snapshot_dict` / `init_message` all
   acquire that same lock. A client therefore waits for the whole in-flight cycle —
   the measured 36.8 s history request is a lock wait, not a data-size problem.

The dominant cost is **repeated history re-derivation**: the moment new evidence
arrives (every cycle in a busy system) the engine re-evaluates *all* retained
samples. Confirmed and quantified below.

---

## 2. Measured findings

### 2.1 Cycle time vs retained history (active mode, correction pass firing)

| label | history H | evidence E | snapshot p50 | peak RSS |
|-------|---------:|---------:|-----------:|---------:|
| fresh | 12      | 12       | 0.7 ms     | 25.6 MiB |
| 6 h   | 720     | 1 500    | 46 ms      | 27.1 MiB |
| 1 d   | 10 800  | 12 000   | 386 ms     | 38.9 MiB |
| 7 d   | 120 960 | 20 000   | **1 080 ms** | 89.5 MiB |

p95 tracks p50 within ~1 % (low variance). `fresh→7 d` is ~**1 500×** cost for
~10 000× history — the growth is super-linear because each snapshot re-reads and
re-derives the growing sample set.

### 2.2 The repeated re-derivation is the delta (7 d, same H/E)

| mode (7 d) | correction pass fires each cycle? | snapshot p50 |
|------------|:---:|-----------:|
| idle  | no  | 74 ms |
| active| yes | **1 080 ms** |

So the historical re-evaluation loop adds ~**1 000 ms (≈14×)** over the baseline at
7 d. This is the "repeated history recalculation" hypothesis, **confirmed**.

### 2.3 Stage attribution at 7 d (H = 120 960, E = 20 000, active)

Per-method timers over one instrumented snapshot (total ≈ 1.26 s):

| stage | sum | calls | note |
|-------|----:|------:|------|
| `_apply_event` | 529 ms | 59 999 (≈3×E) | regex parse of each Ollama record, ~3 replay passes |
| `_replay` | 413 ms | 2 | wraps `_apply_event` (not additive) |
| `chart_rates` | 267 ms | 120 960 (=H) | called once per historical sample |
| `_select_context` | 51 ms | 120 960 (=H) | called once per historical sample |
| `reconstruct_prefill` | 41 ms | 1 | O(H×prefill windows) |
| `history.items()` | 5 ms | 8 | full O(H) list copies, ~8/cycle |

**Ranking (7 d):** `_apply_event`/`_replay` (O(E), ~530 ms) > `chart_rates` (O(H),
~270 ms, worst case O(H×E)) > `_select_context` (O(H), ~50 ms) > `reconstruct_prefill`
(~40 ms) > history copies (~5 ms).

### 2.4 Data-dependence of the `chart_rates` scan

`chart_rates` (telemetry.py:451) contains
`any(since < stamp(record) <= now and re.search(...) for record in self.evidence.values())`.
It short-circuits on the first matching record but does a **full O(E) scan when no
record in the window matches**, and only runs when `prefill == 0`. A small
cProfile (H = E = 1 500, active) showed `chart_rates` cheap (3 ms, 1 501 calls)
because matching records short-circuited it, while `_apply_event` (4 502 calls, 96 ms)
and `re.search` (36 022 calls, 58 ms) dominated. The O(H×E) worst case is real but
is not always the leading term — the O(E) parse and O(H) per-sample calls are.

### 2.5 Lock coupling (dashboard waits the cycle)

Bounded concurrent run (`benchmarks/_lock_test.py`, H = 4 000, E = 2 000, active):
collector cycle p50 ≈ 73 ms, and a dashboard history request blocked up to ~19 ms on
the shared lock — i.e. **reader wait tracks collector cycle time**. On a 7 d / slow
box the same coupling means a client waits for the full ~30 s cycle. This is a
deterministic consequence of the single shared `RLock`; the benchmark only shows the
proportionality at a small scale.

### 2.6 Worst-case scaling (full-scan `chart_rates`)

`benchmarks/_worst_case.py` (E = 2 000 non-matching evidence, correction pass forced):
H = 2 000 → 45 ms; 4 000 → 52 ms; 8 000 → 67 ms; 16 000 → 97 ms — roughly linear in H
at this scale, confirming the per-sample (O(H)) terms dominate before the O(H×E)
scan becomes the amplifier.

---

## 3. Recommendations (ranked by expected impact, smallest → larger)

The requirement is to **sustain a 5 s sampling cadence with 7 d of history on
slower single-core machines**. On the observed host that means cutting the 7 d
cycle by roughly 6× (≈1.08 s → <~180 ms here, so <~5 s on the ~30× slower box).

| # | Change | Attacks | Improves |
|---|--------|---------|----------|
| A | **Bound the historical-correction loop to affected samples only** | O(H) re-evaluation (chart_rates + _select_context + per-sample `_apply_event` walk) | sampling frequency |
| B | **Memoize per-record event interpretation** (parse once, replay the delta) | O(3E) `_apply_event` re-parsing | sampling frequency + responsiveness (shorter lock hold) |
| C | **Index evidence by monotonic timestamp (bisect)** so the `chart_rates` window check is O(log E + k) | O(H×E) worst-case scan | sampling frequency (worst case) |
| D | **Shorten the `engine._lock` hold** (publish the last snapshot; serve reads from it) | lock contention | dashboard responsiveness only |

**Primary (meets the target): A.** When new evidence arrives at ~now, it can only
change samples in a small recent window — not all 120 960. The current loop
(telemetry.py:700) re-derives every retained sample each cycle, which is wasted
work in the steady state. Restricting the loop to samples that new evidence can
actually affect (from the oldest new-evidence stamp up to now) turns O(H) into
O(affected ≈ a few dozen). This is the task's "recalculating only affected
samples"; it is localized to `snapshot()` and preserves the invariants (delayed
corrections keep their original timestamps, request boundaries, context resets,
confirmed zeros, unknown gaps, carried-forward values) because it recomputes
exactly the samples the current code would change and skips only those provably
unaffected (predating all new evidence). It is the smallest change that reliably
reaches the 6× reduction, and it keeps improving as history grows.

**Complementary, lower risk: B.** Memoizing the interpreted effect of each record
removes ~⅔ of the `_apply_event` cost (529 ms → ~180 ms at 7 d) with **no semantic
change** — the same results, computed once instead of on every replay pass. It is
the lowest-risk lever and helps the O(E) term, which does not shrink as H grows.
B is the smallest *individual* change, but on a 30× slower host B alone (≈700 ms
here → ≈20 s there) still misses 5 s, so it is a complement to A, not a substitute.

**C** protects the O(H×E) worst case (idle-with-requests, no matching record in the
window) and is worth doing alongside A for safety, though it is not the leading cost
in the measured common case.

**D does not fix the cadence** — it only stops the dashboard from freezing when a
cycle does run long. Do it for responsiveness, not to meet the 5 s target.

**Smallest reliable change: A** (bounded affected-samples correction), with **B** as
the lowest-risk companion. Neither requires touching the chart/export semantics.

---

## 4. Reproducible commands

Run from the OLMON repo root using the project venv (live service untouched):

```bash
# Tiny self-test (sanity, <1 s)
.venv/bin/python benchmarks/olmon_telemetry_bench.py --smoke

# 7 d active cycle time (the headline number, ~1.1 s here)
.venv/bin/python benchmarks/olmon_telemetry_bench.py --history 120960 --evidence 20000 --mode active --reps 3

# 7 d idle (baseline, no correction pass; ~74 ms here)
.venv/bin/python benchmarks/olmon_telemetry_bench.py --history 120960 --evidence 20000 --mode idle --reps 3

# Per-stage attribution at 7 d
.venv/bin/python benchmarks/olmon_telemetry_bench.py --history 120960 --evidence 20000 --mode active --reps 1 --probe

# cProfile at small scale (stage hot-spot + call counts)
.venv/bin/python benchmarks/olmon_telemetry_bench.py --history 1500 --evidence 1500 --mode active --reps 1 --profile

# Scaling probes
.venv/bin/python benchmarks/_h_sweep.py        # O(H) growth at fixed E
.venv/bin/python benchmarks/_worst_case.py     # full-scan chart_rates worst case
.venv/bin/python benchmarks/_lock_test.py      # dashboard wait tracks cycle time

# (optional) full fresh/6h/1d/7d matrix
.venv/bin/python benchmarks/olmon_telemetry_bench.py --matrix
```

On a slower host (e.g. `zen`), re-run the two 7 d commands and compare the cycle
multiple against this host to validate the ~30× inference.

---

## 5. Source locations (production code — read-only here)

- `src/olmon/core/telemetry.py:599` — `snapshot()`: the collection cycle.
- `src/olmon/core/telemetry.py:700–740` — the historical re-evaluation loop (re-derives **all** H samples when evidence revision changes). Primary target (A).
- `src/olmon/core/telemetry.py:451–455` — `chart_rates` O(E) evidence scan (data/state-dependent; target C).
- `src/olmon/core/telemetry.py:150` `_replay`, `:161` `_apply_event` — ~3×/cycle re-parse of each record (target B).
- `src/olmon/core/telemetry.py:629` / `:741` — per-snapshot `_replay` calls that re-run `_apply_event`.
- `src/olmon/core/history.py:49` — `items()` full O(H) copy, ~8×/cycle.
- `src/olmon/web/service.py:127` — `_run()`: holds `engine._lock` for the whole cycle (target D).
- `src/olmon/web/service.py:101` `history_dicts`, `:92` `snapshot_dict`, `:120` `init_message` — all acquire the same lock.

---

## 6. Trade-offs

- **A (bounded correction):** small code delta inside `snapshot()`; risk is getting
  the "affected window" right for late/backfilled evidence. Mitigated by the
  regression tests in §7 (late-correction must still land at its original timestamp;
  out-of-window samples must be byte-identical to today's output).
- **B (memoize parse):** zero semantic change; the subtlety is that `_apply_event`
  mutates state, so the cache must store the *interpreted delta*, not the function.
  Slightly more code, very low risk to correctness.
- **C (timestamp index):** adds an index to maintain (keep in lockstep with the
  evidence dict and the 20 000-record cap). Bounded benefit in the common case,
  important in the worst case.
- **D (shorter lock):** changes the read path to a published snapshot; must preserve
  atomic visibility of a full snapshot and the corrections list. Improves UX, does
  not change cadence.

---

## 7. Regression test plan (focused)

All additive; run under the existing `tests/conftest.py` isolation fixtures.

1. **Affected-bounds guard** (`tests/test_telemetry.py`): build history, then inject
   *late* (past-stamped) evidence and assert (a) samples inside the affected window
   are corrected at their **original timestamps**, and (b) samples outside the window
   are byte-identical to a pre-optimization run. Protects A against dropping a late
   correction.
2. **Invariant preservation** (`tests/test_telemetry.py`): for a fixed synthetic
   journal, assert identical chart values and quality across: delayed correction,
   request boundary, context reset, confirmed zero, unknown gap, and
   carried-forward sample.
3. **Chart/export agreement** (`tests/test_web_service.py`, `tests/test_history.py`):
   `snapshot.history[i]` and `history_dicts(limit)[i]` agree on value and quality
   for the same index, including after a correction pass.
4. **Cadence budget** (`tests/test_web_service.py` or new `tests/test_scalability.py`):
   at a reduced-but-representative scale, assert `active_cycle < k × idle_cycle`
   (k a small constant), guarding against reintroduction of the O(H×E) regression.
5. **Responsiveness** (`tests/test_web_service.py`): a dashboard history request
   completes within a bound while a slow cycle is in flight (reuse the
   `lock_contention` harness logic). Guards the "reads block for the full cycle"
   behaviour if D is adopted.

---

## 8. What remains unverified (and how to verify)

- **The ~30× slower-host multiple is inferred, not measured** (28–39 s observed ÷
  ~1.08 s here). Verify by running §4's 7 d commands on the slower machine (e.g.
  `zen`) and comparing.
- **Real seams are stubbed**: live `journalctl` drain time, Ollama API latency, and
  `nvidia-smi`/GPU resource reads are excluded. Add per-stage timers to a canary of
  the live service and compare to the synthetic numbers to confirm they are not the
  dominant term on the real box.
- **Client-side (browser) wait** is unmeasured — only server-side lock wait. Record
  a client's round-trip time against the live 5 s service during an active period.
- **The O(H×E) worst case is only bounded, not driven**: in the common case the
  `chart_rates` scan short-circuits. Force a no-match window (idle-with-requests) at
  7 d and confirm it does not dominate.
- **The proposed changes are not implemented** (per scope: production code unchanged).
  Implement a spike, re-run §4, and confirm 7 d active < budget with §7 passing
  before adopting.

---

## 9. Artifacts

- `benchmarks/olmon_telemetry_bench.py` — main harness (stubbing, seeding, `measure_snapshot`,
  `profile_snapshot`, `branch_probe`, `lock_contention`). **Keep.**
- `benchmarks/_h_sweep.py` — O(H) scaling probe (fixed E). **Keep.**
- `benchmarks/_worst_case.py` — full-scan `chart_rates` worst-case probe. **Keep.**
- `benchmarks/_lock_test.py` — dashboard-wait/cycle-time coupling probe. **Keep.**
- `benchmarks/_delayed_scaling.py` — redundant, and a prior run timed out; **superseded**
  by `_h_sweep.py` / `_worst_case.py`. Safe to delete (not referenced by §4).

