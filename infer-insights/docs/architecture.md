# OLMON architecture

This document describes how OLMON is structured and how data flows from the
Ollama API and local system into the terminal and web dashboards.

## Design goals

- **Write the monitoring logic once.** Presentation layers (terminal, web) must
  not re-derive statistics. They consume a shared, fully interpreted snapshot.
- **Keep unknown distinct from zero.** Carried-forward and reconstructed values
  must stay distinguishable from fresh observations.
- **Terminal is dependency-free.** The terminal path uses only the standard
  library. Web dependencies are an optional extra and are imported lazily.
- **Read-only and local by default.** No mutating API calls; web binds to
  localhost unless explicitly told otherwise.

## Layers

```
            ┌───────────────────────────────────────────────┐
            │                CLI (olmon.cli)                │
            │   arg parsing · validation · mode dispatch     │
            └───────────────┬───────────────────────────────┘
                            │
        ┌───────────────────┴───────────────────┐
        │                                       │
┌───────▼───────────┐                ┌──────────▼──────────┐
│   Terminal        │                │        Web          │
│  (olmon.terminal) │                │      (olmon.web)     │
│  renderer · panel │                │ service · routes ·   │
│  · key handling   │                │ websocket · static   │
└───────┬───────────┘                └──────────┬──────────┘
        │  consumes Snapshot                     │ consumes Snapshot
        └───────────────────┬───────────────────┘
                            │
            ┌───────────────▼───────────────────────┐
            │      Telemetry core (olmon.core)      │
            │  TelemetryEngine · models · history · │
            │  ollama_api · journal · resources ·   │
            │  formatting                           │
            └───────────────────────────────────────┘
```

### Core (`olmon.core`)

The core is independent of any presentation: it does not import or emit terminal
rendering, ANSI sequences, HTML, JavaScript or web-framework components.

- `models.py` — the data contracts. A `Quality` enum and typed dataclasses
  (`HostInfo`, `ModelInfo`, `RequestInfo`, `ThroughputSample`,
  `ResourceReading`, `ContextScale`, `Snapshot`). `Snapshot.to_dict()` is the
  single JSON serialisation point.
- `telemetry.py` — `TelemetryEngine` owns request tracking, peaks, prefill
  reconstruction, LOCF, context estimation and history. `snapshot()` returns a
  fully interpreted `Snapshot`.
- `ollama_api.py` — read-only access to `/api/ps` and `/api/version`.
- `journal.py` — a `journalctl` follower that streams JSON records into a
  bounded queue from a reader thread.
- `resources.py` — CPU (`/proc/stat`), RAM (`/proc/meminfo`), NVIDIA
  (`nvidia-smi`) and AMD (DRM/sysfs) readings.
- `history.py` — a bounded, time-retained, in-place-mutable sample buffer.
- `formatting.py` — presentation-agnostic `size`, `duration`, `expiry`.

### Terminal (`olmon.terminal`)

- `renderer.py` — maps a `Snapshot` to dashboard lines. Pure presentation.
- `dashboard.py` — width-aware row composition, meters, charts, legend.
- `controls.py` — keyboard handling (Q / R / L / H, Ctrl+C).

### Web (`olmon.web`)

- `service.py` — `TelemetryService` owns one engine and a background collection
  thread. It is the sole mutator of the engine. Each client has a bounded,
  drop-on-overflow queue so slow clients never block collection.
- `routes.py` — `/api/v1` HTTP endpoints.
- `websocket.py` — `/api/v1/stream` WebSocket; sends the current state on
  connect then tick updates.
- `server.py` — `create_app()` wires the router, WebSocket and static assets;
  `serve()` runs Uvicorn.
- `static/` — `index.html`, `css/dashboard.css`, `js/dashboard.js` and the
  bundled `vendor/echarts.min.js`.

### CLI (`olmon.cli`)

`build_parser()` adds the terminal options and the web options
(`--web`, `--bind`, `--port`, `--history-retention`, `--version`). `_parse()`
converts to validated `TelemetryConfig` / `WebConfig`. `main()` dispatches to
terminal or web. Web dependencies are imported only inside `_run_web()`, so a
missing web stack produces a clear diagnostic and a non-zero exit without
affecting the terminal.

## Quality model

Every numeric series carries a `Quality`:

| Quality | Meaning |
| --- | --- |
| `OBSERVED` | A fresh source observation or a prefill rate measured from counter changes and elapsed journal time. |
| `CALCULATED` | Fresh telemetry-derived context estimate; derived from attributable positions, progress or generation deltas. |
| `RECONSTRUCTED` | A retrospective prefill average backfilled into history. |
| `CARRIED_FORWARD` | A held value (LOCF), distinct from a fresh observation. |
| `ZERO` | A confirmed zero, distinct from unknown. |
| `UNKNOWN` | No usable value; not necessarily inactivity. |

Both presentations render these states distinctly (colours in the terminal;
separate ECharts series in the web view, including a dashed `(LOCF)` series and
a purple reconstructed series).

## Data flow

1. `TelemetryEngine.snapshot()` drains journal events, polls the Ollama API,
   reads resources and updates request tracking.
2. It places generation observations and context estimates using journal event
   time. Prefill counter spans and reported prompt averages can contribute to
   sampling intervals they overlap.
3. It appends a `ThroughputSample` to the bounded history, records eligible
   historical corrections and returns a `Snapshot`.
4. The terminal renderer composes the `Snapshot` into lines.
5. The web service holds the latest `Snapshot` and broadcasts incremental
   messages (new sample, corrections) to connected clients.

## Clocks

- `ThroughputSample.timestamp` uses the monitor's `time.monotonic()` clock.
  Local journal records use the same boot's monotonic clock, with
  `__MONOTONIC_TIMESTAMP` converted from microseconds to seconds. The engine
  uses those source timestamps for attribution and freshness.
- `wall_ms` (UTC wall-clock, milliseconds) is stored per sample for chart time
  axes and display, independent of the monotonic clock.

## Threading

- `Journal` reads in a daemon thread into a bounded queue.
- In web mode, `TelemetryService` runs collection in a daemon thread and is the
  sole mutator of the engine. HTTP handlers and the WebSocket read snapshots
  under the engine lock; they never mutate engine state.

## Multiple applications (GufoMon)

The distribution ships more than one branded application over this core.
GufoMon (`gufomon`, terminal by default and `gufomon --web` for the browser
dashboard) monitors the Gufo inference server through an adapter, not a fork:

- `GufoTelemetryEngine` (`olmon.core.gufo_telemetry`) polls the read-only
  Gufo HTTP surface and produces the same `Snapshot`/`ThroughputSample`
  structures, including the same `Quality` rules. Its rates come from
  cumulative counter deltas; a counter decrease (server restart) discards the
  affected deltas instead of reporting a negative rate. Gufo context occupancy
  is never carried forward. Engine-specific figures travel in the optional
  `Snapshot.stats` rows and are omitted when their source metric is absent.
- `AppIdentity` (`olmon.identity`) carries each application's display strings
  (name, headings, hints, export prefix, legend texts). Entry points inject
  the identity and the engine into the shared presentation layers
  (`render`, `Dashboard.header`, `TelemetryService`, `create_app`, `serve`,
  `build_router`); every parameter defaults to the OlMon value, so existing
  behaviour is unchanged when no injection happens.
- Presentation code never branches on the engine type: it consumes a snapshot
  plus an identity. The web dashboard fetches `GET /api/v1/identity` and
  falls back to the bundled OlMon strings when the endpoint is unavailable.

GufoMon telemetry details, metric mapping and integrity rules are documented
in [gufomon-telemetry.md](gufomon-telemetry.md).
