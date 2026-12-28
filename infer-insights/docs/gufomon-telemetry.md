# GufoMon telemetry reference

*From the workshops of Avalon's Software Emporium.*

This document is the telemetry reference for GufoMon (`gufomon`, terminal by
default and `gufomon --web` for the browser dashboard): which Gufo endpoints
and metrics it reads, how each displayed
figure is derived, and the quality rules that keep estimates, measurements
and gaps distinguishable. The design survey behind it is
[gufomon-discovery.md](gufomon-discovery.md); the implementation plan is
[gufomon-plan.md](gufomon-plan.md).

## Endpoints

GufoMon issues only read-only GET requests, each cycle:

| Endpoint | Purpose | On failure |
| --- | --- | --- |
| `GET /metrics` | Prometheus text scrape (the primary telemetry source). | Rates and statistics are unavailable for the cycle; poll status becomes `poll error` if another endpoint still answers. |
| `GET /v1/models` | Configured served model(s) and advertised context capacity. | Model section is empty; capacity becomes unknown. |
| `GET /props` | Server runtime properties (llama-server's shape): the effective per-session context (`default_generation_settings.n_ctx`) and the configured session count (`total_slots`). | Runtime capacity and session count become unknown; the token estimate is suppressed while the percentage, which needs no capacity, still stands. |
| `GET /health` | Availability cross-check. | Reachability falls back to the other endpoints. |

Reachability is the union: any endpoint answering marks the server online.
GufoMon never issues a mutating call, so it cannot start, stop, reconfigure
or unload the monitored server.

Gufo does not expose its version over HTTP; the version stays `Unknown`.

## Rate derivation

Throughput is measured from cumulative counter deltas, never from the
server's between-request rate gauges (which are stale outside active
requests):

| Series | Derivation | Quality |
| --- | --- | --- |
| Generation rate | Δ`llamacpp:tokens_predicted_total` / Δt between polls | `observed`, or `zero` when the counter did not move within a successful poll |
| 60s OBSERVED | Generated-token delta across the retained ~60-second window | `observed` |
| Prefill rate | Δ`llamacpp:prompt_tokens_total` / Δt (excludes cached tokens) | `observed` / `zero` |
| Cache reuse rate | Δ`llamacpp:prompt_tokens_cached_total` / Δt | statistics row only |
| REQUEST AVG | Cumulative generated tokens ÷ `llamacpp:tokens_predicted_seconds_total` | calculated; spans the server's whole lifetime |

The first poll establishes counter baselines and yields no rates: an
unmeasured rate is unknown (`N/A`), never zero.

**Restart handling.** A counter smaller than its baseline indicates the
Gufo server restarted. GufoMon clears the affected baselines, the rolling
window and the since-reset anchors, and reports the cycle as unknown. A
restart is never plotted as a negative rate.

**Carry-forward (LOCF).** When a poll fails, the last measured generation
and prefill rates may be held forward, visibly dimmed, within the
`--stale-after` limit (unlimited by default). Held values carry
`carried_forward` quality and are never presented as fresh measurements.

## Activity classification

| State | Evidence |
| --- | --- |
| Generating | `llamacpp:requests_processing > 0` with generation-counter movement. |
| Processing prompt | `requests_processing > 0` with prompt-counter movement only. |
| Queued (N deferred) | `llamacpp:requests_deferred > 0` and nothing in flight. |
| Idle | `requests_processing == 0` (a confirmed zero gauge). |
| Activity unknown | A request is in flight but no counter moved this cycle, or the gauge is missing. |
| Gufo unavailable | No endpoint answered this cycle. |

Counter movement while `requests_processing == 0` simply means work
completed before this poll; it does not change the idle classification.

## Context utilisation

Context capacity has two distinct sources, which GufoMon keeps apart:

- **Advertised capacity** — `context_length` from the `/v1/models` entry:
  what the model entry claims, from static configuration.
- **Runtime capacity** — `default_generation_settings.n_ctx` from `/props`:
  the effective per-session context the server actually runs with, alongside
  `total_slots`, the configured session count.

Context occupancy comes solely from `llamacpp:kv_cache_usage_ratio`:

```text
percent = kv_cache_usage_ratio × 100          (clamped to 0–100)
tokens  = kv_cache_usage_ratio × runtime_n_ctx × total_slots
```

The ratio measures in-flight prompt and generated tokens over the server's
total effective context and **excludes retained cache**, so the figure
understates true KV-cache residency. Every view labels it accordingly.
Because the server normalises the ratio by its own effective context, the
percentage needs no capacity input and stays correct even when `/props` is
unavailable; the token estimate needs both runtime values and is suppressed
(unknown) otherwise. The advertised capacity is never substituted for the
runtime capacity in any calculation, and the session count comes from
`/props`, never from the number of visible per-slot counters.

Integrity rules:

- When the ratio is unavailable, context is `unknown` — a gap, never an
  interpolated or zero value.
- When the runtime capacity or session count is unavailable or malformed
  (missing, non-numeric or non-positive), the percentage still stands but
  the token estimate is `unknown`; the advertised value is never presented
  as effective.
- Context is **never carried forward**, even when LOCF holds throughput.
  History samples store the percentage only, so a later capacity change,
  model change or server restart cannot retroactively alter historical
  samples. `llamacpp:n_tokens_max` is a lifetime maximum of in-flight tokens
  and is shown as a statistic, never as current occupancy.

## Workload view

Gufo's metrics expose no per-request identity. The workload row is
therefore an explicit server aggregate (`runner = Aggregate`,
attribution "Server aggregate; no per-request identity") and must not be
read as one request's statistics. `REPORTED AVG` (prefill) shows
`llamacpp:prompt_tokens_seconds` as a server-reported gauge that updates
between requests.

## Statistics panel

The following rows appear only when their source metric is present; an
absent statistic is omitted entirely, never shown as zero.

| Statistic | Source | Notes |
| --- | --- | --- |
| Requests in flight / deferred | `llamacpp:requests_processing` / `..._deferred` | Gauges. |
| Completed requests | `gufo_request_success_total` | Summed across finish reasons. |
| Preemptions | `gufo_request_preemptions_total` | |
| GPU device losses | `gufo_device_lost_total` | Confirmed context losses; a stall indicator. |
| Spec decode acceptance | `llamacpp:spec_decode_num_{draft,accepted}_tokens_total` | Cumulative accepted ÷ draft. |
| Spec acceptance (since reset) | The same counters, anchored at monitor start or the last detected server restart. | |
| Prompt-lookup acceptance | `gufo_spec_lookup_{,accepted_}tokens_total` | Cumulative. |
| Prefix-cache hit rate | `gufo_prefix_cache_{queries,hits}_total` | Prompt tokens reused from cache. |
| Cache reuse rate | Measured cached-token counter delta. | Per-interval. |
| Mean time to first token / queue time / end-to-end latency / time per output token | Histogram `sum ÷ count` of `gufo_time_to_first_token_seconds`, `gufo_request_queue_seconds`, `gufo_e2e_request_latency_seconds`, `gufo_time_per_output_token_seconds` | **Cumulative since server start**, not windowed. |
| Lifetime max in-flight tokens | `llamacpp:n_tokens_max` | Not current occupancy. |
| Reported generation / prefill | `llamacpp:predicted_tokens_seconds` / `llamacpp:prompt_tokens_seconds` | Server-reported; updates between requests. |
| Session N generated | `gufo_slot_generated_tokens_total{slot}` | One row per session. |

## Model information

The `/v1/models` list is server configuration, not load state. GufoMon
labels the entry "Server configuration; not load state". Quantisation,
size, VRAM and keep-alive are not exposed by Gufo and remain `N/A`.
`context_length` is the **advertised** capacity from the model entry; the
**runtime** capacity and session count come from `/props` and are displayed
alongside it (the terminal and the web table show
`<advertised> advertised | <runtime> runtime tokens (<n> sessions)`, and an
unavailable runtime capacity stays `N/A` rather than falling back to the
advertised value). The serialised model record carries
`context_capacity_runtime` and `context_sessions` next to
`context_length`.

## Exports and serialisation

History export (`gufomon-history-YYYYMMDD-HHMMSS-mmm.json/.csv`) and the
WebSocket/init payloads include per-sample quality fields and the
`stats` list with the same `label`/`value`/`detail`/`kind` structure the
terminal renders. Unknown values serialise as `null`, never as zero.

## Known ambiguities

- The exact update semantics of `llamacpp:predicted_tokens_seconds` and
  `llamacpp:prompt_tokens_seconds` are undocumented; they are treated as
  stale between-request gauges and confined to the statistics panel.
- `kv_cache_usage_ratio` excludes retained cache by its own definition;
  no Gufo metric reports total KV-cache residency.
- Histogram means are cumulative since server start; GufoMon cannot
  window them without retaining raw buckets, which it does not do.
- The `kv_cache_usage_ratio` denominator is taken from the metric's HELP
  text ("over sessions times context"): the server's total effective
  context. At a single session this is indistinguishable from the
  per-session context, and Gufo exposes no metric that confirms the scaling
  at multiple sessions.
- Whether `/v1/models` `context_length` tracks a `--context` override has
  not been verified against a running Gufo (verification would require
  restarting the service, which GufoMon never does). GufoMon therefore
  treats it as advertised configuration only, never as effective capacity.
- Client-harness context limits are invisible to Gufo's HTTP surface and
  are not reported.