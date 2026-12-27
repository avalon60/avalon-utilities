# GufoMon discovery and telemetry capability report

*From the workshops of Avalon's Software Emporium.*

Date: 2026-12-27. Subject: Gufo v0.45.0 (3b440f2) running as
`gufo.service` on Zen at `http://127.0.0.1:8080`, serving
`qwen4-35b-a3b-q4` as model id `qwen` (DFlash2 speculative decoding,
1 session, context 1 048 576 tokens per session).

This report records what the running Gufo instance actually exposes,
verified by read-only HTTP probes and journal inspection. No Gufo
configuration, restart or reconfiguration was performed.

## 1. HTTP surface

| Endpoint | Result | Notes |
| --- | --- | --- |
| `GET /` and `GET /health` | `200 {"status":"ok"}` | Liveness only; no version, uptime or model detail. |
| `GET /v1/models` | `200` OpenAI-style list | `id`, `created`, `owned_by: "gufo"`, `context_length` (1048576), `architecture.input_modalities`. Static: reflects the served configuration, not "loaded now" state. |
| `GET /metrics` | `200` Prometheus text `0.0.4` | The primary telemetry source; see section 2. |
| `GET /cache`, `/cache/events` | `404` | Experimental cache listing exists but requires the server to start with `--cache-events`; not enabled on this instance. |
| `/version`, `/api/version`, `/v1/version`, `/stats`, `/openapi.json`, `/docs` | `404` structured JSON errors | **Gufo does not report its server version over HTTP.** |

Unknown paths return a structured JSON error
(`{"error":{"message":...,"code":"not_found"}}`), which is useful for
distinguishing "reachable but unknown route" from "unreachable".

## 2. `/metrics` contents (verified live)

Metric names are a mix of `gufo_*` and `llamacpp:*` (colon-containing)
names. All values below were observed on the live instance.

### Directly reported gauges and counters

| Metric | Type | Semantics (per HELP text unless noted) |
| --- | --- | --- |
| `llamacpp:predicted_tokens_seconds` | gauge | "Generation speed in tokens per second". **Observed to stay constant during decoding and change only between requests**; consistent with a rate for the most recently completed request. Exact internal semantics are not documented; treat as server-reported, not live. |
| `llamacpp:prompt_tokens_seconds` | gauge | "Prompt processing speed in tokens per second"; same update behaviour as above. |
| `llamacpp:requests_processing` | gauge | Admitted requests in flight, including cache preparation. Observed `0`→`1` during a live generation. |
| `llamacpp:requests_deferred` | gauge | Requests waiting for a session. |
| `llamacpp:kv_cache_usage_ratio` | gauge | "In-flight prompt and generated tokens over sessions times context; **excludes retained cache**". Observed rising smoothly during decoding. This is the only context-occupancy signal. |
| `llamacpp:n_tokens_max` | counter | "Largest observed n_tokens" — a lifetime maximum of in-flight token counts; does not reset between requests. |
| `llamacpp:prompt_tokens_total` | counter | Prompt tokens processed, **excluding** cache hits. |
| `llamacpp:prompt_tokens_cached_total` | counter | Prompt tokens reused from cache. |
| `llamacpp:prompt_seconds_total` | counter | Cumulative prompt-process time. |
| `llamacpp:tokens_predicted_total` | counter | Total tokens generated. |
| `llamacpp:tokens_predicted_seconds_total` | counter | Cumulative predict (decode) process time. |
| `llamacpp:spec_decode_num_drafts_total` | counter | Speculative verification rounds. |
| `llamacpp:spec_decode_num_draft_tokens_total` | counter | Draft tokens proposed. |
| `llamacpp:spec_decode_num_accepted_tokens_total` | counter | Draft tokens accepted. |
| `gufo_spec_lookup_tokens_total` / `..._accepted_tokens_total` | counters | Prompt-lookup speculative copies proposed/accepted. |
| `gufo_prefix_cache_queries_total` / `gufo_prefix_cache_hits_total` | counters | Cache queries/hits in prompt tokens. |
| `gufo_prompt_tokens_total` | counter | Prompt tokens admitted **including** cached tokens. |
| `gufo_request_success_total{finished_reason}` | counter | Completed requests by finish reason (`stop`, `length`). |
| `gufo_request_preemptions_total` | counter | Requests stopped to free shared session state. |
| `gufo_device_lost_total` | counter | Confirmed GPU context losses (a stall indicator). |
| `gufo_slot_prompt_tokens_total{slot}` | counter | Per-session prompt tokens (cache excluded). |
| `gufo_slot_prefill_seconds_total{slot}` | counter | Per-session prefill time. |
| `gufo_slot_generated_tokens_total{slot}` | counter | Per-session generated tokens. |
| `gufo_slot_decode_seconds_total{slot}` | counter | Per-session decode time. |
| `gufo_slot_draft_tokens_total{slot}` / `gufo_slot_draft_accepted_tokens_total{slot}` | counters | Per-session draft/accepted tokens. |

### Histograms (cumulative buckets, sum and count)

| Metric | Useful derived statistics |
| --- | --- |
| `gufo_request_queue_seconds` | Mean admission queue time (`sum/count`). |
| `gufo_time_to_first_token_seconds` | Mean time to first token. |
| `gufo_e2e_request_latency_seconds` | Mean end-to-end latency. |
| `gufo_time_per_output_token_seconds` | Mean time per output token (successful requests). |
| `gufo_inter_token_latency_seconds` | Inter-token latency distribution. |
| `gufo_decode_submission_rows` | Rows per decode call (batch shape). |
| `gufo_request_prefill_time_seconds` | Per-request timed prefill work. |
| `gufo_request_decode_time_seconds` | Per-request timed decode work. |
| `gufo_request_prompt_tokens` | Prompt-token distribution per request. |
| `gufo_request_generation_tokens` | Generation distribution per request. |
| `gufo_request_params_n`, `gufo_request_params_max_tokens` | Requested parameter distributions. |

Histograms are cumulative since server start; only means and distributions
can be derived, and bucket boundaries are coarse.

## 3. Journal (journald) observations

The service logs structured lines (`[http] event=received/completed`,
`[loader] event=load_completed`, `[cache] event=...`) including per-request
completion records with `prompt_tokens`, `prefill_tokens`,
`generated_tokens`, `duration_ms` and `finish` reason, plus a
`load_completed` record with `model`, `sessions`, `context_tokens` and
`speculative` mode. Journal reading is therefore a possible future source
for request-level detail and server version (from `load_completed`), but
GufoMon v1 relies solely on the read-only HTTP surface; journal parsing is
documented as a future extension, not implemented.

## 4. CLI observations

- `gufo --version` reports the version, but that is a local CLI call, not
  server telemetry; GufoMon must not shell out to it to answer "which
  server version is this".
- `gufo serve llm --help` documents `--sessions`, `--context`,
  `--speculative`, `--cache-events` and stall/timeout options, confirming
  the meanings of several metric families.
- Multiple instances are expected to coexist on different
  `--host`/`--port` combinations, so the monitored address must be
  configurable per monitor instance.

## 5. Metric capability matrix for GufoMon

| OlMon capability | Gufo equivalent | Source and method | Confidence |
| --- | --- | --- | --- |
| Server availability | Yes | `/health` + `/metrics` reachability | Direct |
| Server version | **No** | Not exposed over HTTP | Unavailable — show `Unknown` |
| Active model identity | Partial | `/v1/models` `id`; static config, not load state | Direct but static |
| Context capacity | Yes | `/v1/models` `context_length` × session count (session count not exposed; per-slot counters imply slots) | Direct |
| Context occupancy | Partial | `kv_cache_usage_ratio` × capacity. **Excludes retained cache**, so it understates true KV-cache residency | Calculated from a reported ratio |
| Quantisation / model size / GPU split | **No** | Not exposed | Unavailable |
| Keep-alive | **No** | Gufo has no keep-alive unloading concept | Unavailable |
| Prompt/prefill rate | Yes | Δ`llamacpp:prompt_tokens_total` / Δt (cache excluded); Δ`prompt_tokens_cached_total` for cache reuse | Calculated (measured counters) |
| Generation rate | Yes | Δ`llamacpp:tokens_predicted_total` / Δt | Calculated (measured counters) |
| Reported average rates | Partial | `predicted_tokens_seconds`, `prompt_tokens_seconds` gauges update between requests only; exact semantics undocumented | Server-reported, stale between requests |
| Current / average / peak throughput | Yes | Current = latest measured rate; peak = max measured since reset; average = cumulative counter ratio or windowed | Calculated |
| Request identity (runner/slot/task) | **No** per-request identity in metrics | Only aggregates; `gufo_slot_*` labels give session ids | Unavailable — show aggregate workload |
| Request queue | Yes | `requests_processing`, `requests_deferred`, queue-time histogram mean | Direct |
| Speculative decoding stats | Yes | Draft/accepted counters, global and per-slot; prompt-lookup counters | Direct |
| Session utilisation | Partial | Per-slot counters; slot count discoverable from label set only | Direct |
| Latency statistics | Yes | Histogram means (TTFT, queue, e2e, per-output-token) | Calculated from cumulative histograms |
| GPU temperature / memory | Yes (host-local) | Existing `ResourceCollector` AMD sysfs readings (monitor host = GPU host for Gufo) | Direct (host) |
| Prefill reconstruction / LOCF provenance | Yes | Same history/quality machinery as OlMon | Shared infrastructure |

## 6. Limitations and ambiguities

1. **No server version over HTTP.** GufoMon will display `Unknown` rather
   than guess. (The journal and local CLI know it; neither is authoritative
   for a remote instance.)
2. **Rate gauges are not live.** `predicted_tokens_seconds` and
   `prompt_tokens_seconds` do not track the in-flight request; they change
   between requests and their precise semantics are undocumented. GufoMon
   therefore measures rates from counter deltas and shows the gauges only
   as clearly-labelled server-reported values.
3. **Context occupancy excludes retained cache.** `kv_cache_usage_ratio`
   measures in-flight tokens only. GufoMon labels it accordingly and never
   presents it as total KV-cache residency.
4. **No per-request identity.** Metrics are server aggregates. GufoMon
   presents an aggregate workload view; it must not imply per-request
   attribution.
5. **Counter resets on server restart.** Deltas across a reset are
   discarded, not treated as negative rates; the model identity change is
   detected from `/v1/models`.
6. **Histogram means are cumulative** since server start; they are not
   windowed averages.
7. **`/v1/models` is static configuration.** It cannot prove a model is
   loaded and serving; activity inference comes from `requests_processing`
   and counter movement.
