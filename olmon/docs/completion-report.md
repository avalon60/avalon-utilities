# OLMON-1 completion report

Ticket: **OLMON-1 — Web Option.** Refactor the standalone `olmon.py` into an
installable package with a shared telemetry core and an optional web dashboard,
preserving terminal behaviour.

**Status:** remediation in progress; acceptance remains open. Earlier completion
claims did not establish browser functionality: the context chart target mismatch
prevented startup and connection status was written to the WebSocket object.
The historical test count below is not evidence of live browser or GPU acceptance.

## Implemented functionality

- **Installable package** using the `src` layout, with an `olmon` console script
  (`olmon.cli:main`) and an independent standalone `olmon.py` terminal implementation.
- **Shared telemetry core** (`olmon.core`): Ollama API, journal following,
  CPU/RAM/GPU resource collection, request tracking, prefill reconstruction,
  LOCF, context estimation and bounded history — all presentation-independent.
- **Typed `Snapshot`** consumed by both presentations; `Quality` keeps unknown,
  zero, carried-forward and reconstructed values distinct.
- **Terminal dashboard** preserved (keyboard Q/R/L/H/Ctrl+C, legend, adaptive
  context scale, unknown-vs-zero distinction, held-sample rendering).
- **Web dashboard** (`olmon.web`): FastAPI + Uvicorn, WebSocket stream, vanilla
  JS with a locally bundled ECharts, dark responsive theme, three synchronised
  history charts, read-only.
- **Optional `[web]` extra** — the terminal has no third-party dependencies.
- **Configurable bounded history retention** (default 24 h / 86400 s) via
  `--history-retention`.
- **Packaging** via `pyproject.toml`; sdist and wheel build and install cleanly.
- **Automated tests** (86) for core, terminal and web, all without a live
  Ollama service or GPU.
- **Documentation**: README, `docs/architecture.md`,
  `docs/web-dashboard.md`.

## Architectural decisions

- **Single source of truth.** The core produces one `Snapshot`; the terminal
  renderer and the web service each only present it. No statistics logic is
  duplicated between presentations.
- **Core is presentation-agnostic.** `olmon.core` imports no rendering, ANSI,
  HTML, JavaScript or web-framework code.
- **Thread safety in web mode.** `TelemetryService` runs collection in one
  background thread and is the sole mutator of the engine; clients read under
  the engine lock and broadcast from bounded, drop-on-overflow queues, so slow
  clients cannot block collection.
- **Lazy web dependencies.** `olmon.cli` imports the web stack only inside
  `_run_web()`, so a missing extra yields a clear diagnostic without affecting
  the terminal.
- **Monotonic vs wall clocks.** `time.monotonic()` drives hold/reconstruction
  logic; a separate `wall_ms` (UTC) field drives chart time axes, so NTP steps
  cannot distort the analytics.
- **Name-collision handling.** The standalone `olmon.py` shares a name with the
  package. Tests force `src/` to the front of `sys.path`; installed commands
  use the package entry point. The standalone script retains its own logic.

## New and modified files

- `pyproject.toml` — packaging, `[web]`/`[dev]` extras, entry point, pytest config.
- `olmon.py` — retained independent standalone implementation.
- `src/olmon/{__init__,__main__,cli,config}.py`
- `src/olmon/core/{__init__,models,ollama_api,journal,resources,history,formatting,telemetry}.py`
- `src/olmon/terminal/{__init__,controls,dashboard,renderer}.py`
- `src/olmon/web/{__init__,server,service,routes,websocket}.py`
- `src/olmon/web/static/{index.html,css/dashboard.css,js/dashboard.js,vendor/echarts.min.js}`
- `tests/{conftest,test_config,test_formatting,test_models,test_history,test_ollama_api,test_resources,test_journal,test_telemetry,test_terminal_render,test_web_service,test_web_api}.py`
- `README.md`, `docs/architecture.md`, `docs/web-dashboard.md`, `.gitignore`
- `docs/completion-report.md` (this file)

**Fixes made during completion:**
- `renderer.py` now passes `context_scale` and `stale_after` to the history
  charts (previously the adaptive context scale and finite LOCF hint were
  dropped, contradicting the preserved terminal behaviour).
- `web/server.py` WebSocket route changed from a `lambda ws` (which FastAPI
  treated as a required `ws` query parameter and would have broken the live
  connection) to a `WebSocket`-annotated endpoint.

## Dependency changes

- **Terminal:** standard library only — unchanged, no new required dependencies.
- **`[web]` extra (new):** `fastapi>=0.110`, `uvicorn[standard]>=0.27`.
- **`[dev]` extra (new):** `pytest>=8`, `httpx>=0.27`.
- **Runtime assets:** `echarts@5.5.1` (`vendor/echarts.min.js`) is bundled as
  package data; no CDN or internet dependency at runtime.

## Test coverage and results

`86 passed` (stable across repeated runs), no live Ollama service, GPU or
journal access required.

- **Core:** `telemetry` (quality classification, prefill reconstruction, LOCF
  carry and barriers, chart-rate states, offline/online snapshots, reset,
  retention-bound history), `history`, `models`/`Snapshot` serialisation,
  `formatting`, `ollama_api` availability/error handling, `resources`
  (CPU/RAM/NVIDIA/AMD, shared-RAM flag), `journal` (degraded mode and reader
  thread).
- **Terminal:** render regression including adaptive context scale, LOCF hint,
  legend, footer, colour on/off, offline state, narrow terminals.
- **Web:** service (client registry, bounded broadcast, start/stop), HTTP API
  (`/status`, `/models`, `/telemetry`, `/history` limits), static assets, and
  the WebSocket stream — via the real `create_app()` wiring.

## Install and run

```bash
# Terminal only
pip install .
olmon

# Terminal + web
pip install ".[web]"
olmon --web --port 8765          # open http://127.0.0.1:8765

# Development
pip install ".[web,dev]"
python -m pytest
python -m build
```

## Known limitations

- Journal parsing depends on Ollama runner message formats and may need
  updating for different versions or backends.
- History is transient; not persisted across restarts.
- `--host` changes only the API endpoint; journal/CPU/RAM/GPU remain local.
- FastAPI emits an `on_event` deprecation warning (functional, not an error);
  migration to lifespan dependencies is a follow-up candidate.

## Outstanding live validation

- In-browser interaction (chart zoom, range switching, LOCF/legend/adaptive
  toggles, CSV/JSON export) has not been exercised in a real browser in this
  environment; the underlying endpoints, static assets and WebSocket `init`
  message are verified via the test client and a live server boot.
- Reconstructed/prefill series rendering against real multi-request load has
  not been visually confirmed.

## Deviations

None from the ticket scope. Multi-host aggregation, SQLite persistence and PyPI
publication remain out of scope as specified.


## 22 December 2026 remediation

Corrected the context chart DOM target and WebSocket status element, exposed
chart startup and stream update errors, and added a reconnecting label. The
compact navy interface uses tables, responsive panels and a detailed sidebar
legend derived from the standalone script. Throughput LOCF visibility leaves
retained context untouched. Historical corrections continue replacing samples
by timestamp. Export now follows the chart zoom window. Invalid saved ranges
are ignored. Chart sections collapse and offer expansion.

The API, collection ownership, history retention and telemetry algorithms are
unchanged. This is a presentation remediation, not proof of complete parity
between independent standalone and packaged telemetry implementations.

Focused checks: `node --test tests/test_dashboard.cjs` covers chart startup,
independent Ollama/stream status, reconnect, LOCF visibility, context retention,
unknown versus zero and reconstructed historical corrections. Browser rendering,
live journal/Ollama, AMD/NVIDIA and wheel validation must be recorded separately;
these are not implied by JavaScript tests.

Remediation verification recorded by the implementer:
- JavaScript syntax check and the Node dashboard behaviour tests passed.
- Focused telemetry/history tests: 22 passed. Web service tests: 7 passed.
- CLI help via the packaged module passed.
- Web API pytest stalled in the first fixture at Starlette TestClient startup.
  A bounded rerun with faulthandler showed AnyIO's blocking portal waiting before
  endpoint execution; terminated after 15 seconds. This suite is unverified.
- Coordinator browser evidence: all three charts initialised; WebSocket connected
  while Ollama was offline; samples and resource panels updated; LOCF, pause,
  legend, collapse and accessible expansion controls worked without console
  errors. Live Ollama and GPU telemetry remain unverified.
