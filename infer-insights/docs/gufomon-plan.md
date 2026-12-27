# GufoMon implementation plan

*From the workshops of Avalon's Software Emporium.*

Companion to [gufomon-discovery.md](gufomon-discovery.md). Scope: add
GufoMon (Gufo monitoring) to the `infer-insights` package alongside the
existing OlMon functionality, sharing all practical infrastructure.

> **Revision (2026-12-27, post-implementation):** at the user's request the
> two entry points were consolidated into one. GufoMon now ships a single
> `gufomon` command that runs the terminal dashboard by default and the web
> dashboard with `gufomon --web`, mirroring `olmon`; `gufomon-tui` was
> removed. References to `gufomon-tui` below describe the original plan.

## 1. Guiding decisions

- **One package, two applications.** GufoMon ships in the existing
  `infer-insights` distribution (`src/olmon` package) with new console
  entry points `gufomon` (web) and `gufomon-tui` (terminal). No new
  PyPI distribution, no package rename, and the `olmon` entry point and
  OlMon identity are untouched.
- **Adapter, not fork.** A new Gufo telemetry engine produces the same
  `Snapshot`/`ThroughputSample`/`Quality` structures that the terminal
  renderer, web service, WebSocket stream, charts and export already
  consume. History, resources, formatting, LOCF semantics, web
  infrastructure and export are reused unmodified where possible.
- **Engine selection is explicit.** Presentation code never branches on
  "is this Gufo?"; it consumes snapshots plus a small display-identity
  object supplied by the application entry point.
- **Telemetry integrity.** Rates are measured from counter deltas
  (`Quality.OBSERVED`/`CALCULATED`); server-reported gauges are labelled
  as reported and may be stale; missing telemetry stays `None`
  (`Quality.UNKNOWN`) and is never shown as zero; context occupancy is
  labelled as excluding retained cache; restart counter resets are
  detected and discarded.
- **Strictly read-only.** GufoMon issues only `GET /health`,
  `GET /v1/models` and `GET /metrics`. It never starts, stops or
  reconfigures Gufo.

## 2. New modules

| Module | Responsibility |
| --- | --- |
| `src/olmon/core/prometheus.py` | Minimal Prometheus text-format parser (names with `:` and `_`, labels, histograms, HELP lines). Pure standard library; malformed input degrades to "metric absent". |
| `src/olmon/core/gufo_api.py` | Read-only Gufo HTTP access: `get_health`, `get_models`, `get_metrics`; mirrors `ollama_api.py` conventions (stdlib urllib, no proxies, 2 s timeout, typed errors). |
| `src/olmon/core/gufo_telemetry.py` | `GufoTelemetryEngine`: polls the Gufo endpoints each cycle, measures rates from counter deltas, tracks peaks, rolling 60 s windows, restart detection, speculative-decoding and queue/session statistics, and assembles a `Snapshot`. Reuses `HistoryBuffer`, `ResourceCollector`, `models` and `formatting`. |
| `src/olmon/identity.py` | `AppIdentity`: display name, tagline, engine label, endpoint label, idle hints, export filename prefix, request-heading template. Two constants: `OLMON_IDENTITY`, `GUFOMON_IDENTITY`. |
| `src/olmon/gufo_cli.py` | `gufomon` / `gufomon-tui` command lines: `build_parser`, `main`, `main_terminal`. Address resolution: `--host` argument, then `GUFO_HOST` environment variable, then default `http://127.0.0.1:8080`. Reuses `config.py` validators and both presentation loops via a shared engine factory. |

## 3. Changes to existing modules (all backwards compatible)

| Contract | Change | Dependency classification |
| --- | --- | --- |
| `Snapshot` (`core/models.py`) | New optional field `stats: list[ResourceReading] = []` for Gufo-specific statistics rows (spec acceptance, queue, latency means, sessions). Serialised in `to_dict`. | OlMon producers unaffected (default empty); web/terminal consumers render only when present. |
| `HostInfo` | No new fields. GufoMon sets `version='Unknown'` and reuses `journal_status` to carry its poll status (`polling`, `poll error`), documented as such. | Intentionally compatible. |
| `TelemetryService` (`web/service.py`) | Optional `engine` constructor parameter; defaults to building the Ollama engine exactly as today. | Existing tests/callers intentionally compatible. |
| `create_app` / `serve` (`web/server.py`) | Optional `identity` and `engine` parameters; FastAPI title and a new `GET /api/v1/identity` route use it; defaults preserve OlMon behaviour. | Additive route; existing routes unchanged. |
| `routes.py` | New `/api/v1/identity` endpoint (static mapping per app). | Additive. |
| `terminal/renderer.py`, `terminal/dashboard.py` | `render()`/`Dashboard.header` accept an optional identity; defaults reproduce current OlMon output byte-for-byte. New optional `stats` section rendering. | OlMon regression tests must pass unchanged. |
| `web/static/index.html`, `js/dashboard.js` | Dashboard fetches `/api/v1/identity` and applies display strings (title, brand, endpoint/version labels, idle hint, export prefix, legend texts) with the current Ollama strings as fallback. Adds a statistics list rendering for `snapshot.stats`. | `test_dashboard.cjs` sandbox must keep passing; identity fetch is optional (failure → fallback). |
| `pyproject.toml` | Add `gufomon` and `gufomon-tui` scripts; extend description/keywords. Version bumped to 0.4.0 via the release utilities (keeps `__init__.py` in sync). | Entry points additive; wheel must contain new modules (`packages.find` already covers `src`). |
| `README.md`, `docs/` | GufoMon installation, options, telemetry reference and limitations; Avalon branding retained. | Documentation only. |

No change to `TelemetryEngine` (Ollama), `journal.py`, `ollama_api.py`,
`history.py`, `resources.py`, `formatting.py`, `config.py` public
behaviour, existing CLI options, or the CLI option registry: GufoMon
reuses OlMon's established option names (`--host`, `--port`, `--bind`,
`--interval`, ...) with identical semantics, plus `GUFO_HOST`.

## 4. Gufo engine behaviour

1. **Cycle:** fetch `/metrics`, `/v1/models`, `/health`; classify
   availability from all three independently (metrics failure with health
   OK is reported, not hidden).
2. **Rates:** generation = Δ`tokens_predicted_total`/Δt; prefill =
   Δ`prompt_tokens_total`/Δt (cache excluded); cache-reuse rate reported
   separately. A counter decrease (restart) resets baselines and yields
   `UNKNOWN` for that cycle.
3. **Activity:** `requests_processing > 0` with generation movement →
   `Generating`; with prompt movement → `Processing prompt`;
   `requests_deferred > 0` → queue note; steady counters with
   `requests_processing == 0` → `Idle` (known zero); movement without a
   processing gauge → `Activity unknown`.
4. **Context:** `kv_cache_usage_ratio × context_length` when both are
   present; labelled "in-flight, excludes retained cache". `n_tokens_max`
   shown as a lifetime maximum statistic, never as current occupancy.
5. **Statistics rows:** spec-decode acceptance (accepted/draft tokens,
   cumulative and since last reset of the monitor), prompt-lookup
   acceptance, prefix-cache hit ratio, completed requests, preemptions,
   device-lost count, mean TTFT/queue/e2e/per-output-token from histogram
   sums/counts, per-slot token totals.
6. **History:** one `ThroughputSample` per cycle with per-series quality;
   LOCF/stale rules identical to OlMon; web retention identical.
7. **Reset:** the terminal `R` key and engine `reset()` clear peaks,
   windows and history without touching the server.

## 5. Testing strategy

- `tests/test_prometheus.py`: parser incl. colon names, labels,
  histograms, malformed/absent input.
- `tests/test_gufo_api.py`: stubbed transport; unavailable server,
  non-JSON, wrong shapes.
- `tests/test_gufo_telemetry.py`: delta rates, restart reset, model
  change, missing/partial metrics (never zero-fabricated), activity
  states, context labelling, stats rows, export round-trip.
- `tests/test_gufo_cli.py`: defaults, `GUFO_HOST`, `--host`, validation,
  entry-point wiring.
- Web: identity endpoint, service with an injected Gufo engine, snapshot
  serialisation incl. `stats`.
- Terminal: Gufo snapshot renders; OlMon render output unchanged.
- Packaging: wheel build, clean-venv install, `gufomon`/`gufomon-tui`
  entry points, `utils/test_wheel_install.sh`.
- Regression: full `python -m pytest` and
  `node --test tests/test_dashboard.cjs`.
- Live integration against the running Zen instance (read-only GETs
  only; no service restart or reconfiguration).

Test scope (focused vs full regression) is confirmed with the engineer
before running, per the test-design guardrail.

## 6. Deliverables

1. This plan and the discovery report.
2. Implementation as above.
3. Automated tests and results.
4. Updated README, telemetry reference
   (`docs/gufomon-telemetry.md`), architecture notes.
5. Development wheel `infer_insights-0.4.0-py3-none-any.whl` verified in
   a clean virtual environment.
6. Handoff report (`docs/gufomon-handoff.md`).

Out of scope without further approval: PyPI publication, merging to
`main`, journal-based Gufo telemetry, and any Gufo service changes.
