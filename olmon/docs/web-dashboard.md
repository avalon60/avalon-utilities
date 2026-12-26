# OLMON web dashboard

The web dashboard is an optional, read-only browser view of the same telemetry
core that drives the terminal. It requires no internet connection at runtime:
ECharts is bundled locally under `olmon/web/static/vendor/`.

## Running

```bash
pip install ".[web]"
olmon --web                                # http://127.0.0.1:8765
olmon --web --port 9000                    # custom port
olmon --web --bind 0.0.0.0 --port 8765     # expose to a trusted network
olmon --web -i 2 --history-retention 43200 # faster refresh, 12 h of history
```

The server binds to `127.0.0.1` by default. Change `--bind` only when you
intend to expose the dashboard, and prefer a trusted network.

## Layout

- **Top bar** — connection, activity and freshness pills, WebSocket status, and
  the controls.
- **Panels** — overview, loaded models, inference statistics, prefill
  statistics and system resources.
- **History charts** — three charts (generation, prefill, context utilisation)
  with one shared time-range navigator beneath them. Side by side uses three
  columns when the chart area has at least 960 CSS pixels. At smaller sizes
  the charts stack and the saved preference applies again when space returns.

## Controls

| Control | Action |
| --- | --- |
| `5m / 15m / 1h / 6h / 24h` | Select the visible history range. |
| `Live` | Return to the live (right-edge) view. |
| `Pause` | Freeze live scrolling without stopping telemetry. Resume follows the latest data if the view was still in Live mode. |
| `Side by side` | Switch between stacked charts and a responsive three-column layout. |
| `Compact / Detailed` | Change chart height and how much of the statistics panels is shown. Both modes support either chart layout. |
| `Shared time range` | Drag the handles to zoom or drag the selection to pan all three charts. With the navigator focused, use Left and Right to pan and `+` or `-` to zoom. |
| `LOCF` | Show or hide held generation and prefill readings. The button counts these readings in the selected time range. With `0 held`, switching the control changes only its status. |
| `Legend` | Show or hide the chart legend. |
| `Adaptive` | Toggle the adaptive versus fixed context scale. |
| `CSV` | Export the selected history range as CSV. |
| `JSON` | Export the selected history range as JSON. |

Chart preferences (range, layout, display mode, LOCF, legend and context scale)
are remembered in the browser.

## Charts and quality rendering

Hover over a chart to see the linked crosshairs and dark tooltips. Each tooltip
shows the timestamp and available values with series colours and measurement
quality labels. A gap may leave a chart without a reading at that timestamp.

Scroll over a chart to zoom and drag within it to pan. All charts and the
shared navigator follow the same time window. A manual zoom or pan stops live
scrolling while telemetry continues to arrive. **Live** returns to the newest
sample using the selected preset.

Each series is split by sample quality so the states stay visually distinct,
matching the terminal:

- Observed throughput and fresh calculated context estimates use solid colours.
  Context retains legacy `observed` values for compatibility; new estimates
  export as `calculated`. Rounded progress does not prove completion or zero.
- Carried-forward (LOCF) throughput uses dimmer bars labelled `(LOCF)`.
  The `LOCF` control hides those bars. Retained context uses a dashed series
  with markers and stays visible.
- Purple prefill bars show the runner's reported prompt-evaluation average
  attributed to an eligible historical interval. Yellow observed prefill uses
  counter changes over elapsed journal time. Both show active-phase tokens/s.
  Partial intervals retain the full rate.
- Unknown samples are gaps, distinct from confirmed zeros.

Generation shows the runner's current rolling tokens/s. Context shows a
point-in-time percentage estimate or its last eligible retained value. A
delayed journal batch can correct history. CSV and JSON export the selected
history values and quality labels, including any corrections already received.
See the [history measurement contract](../README.md#how-the-history-measurements-are-timed).

## HTTP API

Base path `/api/v1`. All endpoints are read-only.

| Endpoint | Description |
| --- | --- |
| `GET /api/v1/status` | Host and service reachability information. |
| `GET /api/v1/models` | Loaded models and context estimates. |
| `GET /api/v1/telemetry` | The latest fully interpreted snapshot. |
| `GET /api/v1/history?limit=N` | The most recent `N` history samples (`N` between 1 and 100000). |
| `WS /api/v1/stream` | Live telemetry stream (see below). |

Static assets (`/`, `/css/dashboard.css`, `/js/dashboard.js`,
`/vendor/echarts.min.js`) are served from the bundled `static` directory.

## WebSocket stream protocol

On connect, the server sends one `init` message with the current snapshot and
retained history, then periodic `tick` messages:

```jsonc
{ "type": "init", "snapshot": { … }, "history": [ { … } ] }
{ "type": "tick", "snapshot": { … }, "appended": { … }, "corrections": [ { … } ] }
```

- `appended` is the newly added sample for the cycle.
- `corrections` are retrospective in-place updates (for example, prefill
  reconstruction or LOCF carry) that the client merges into its history by
  `wall_ms`.

## Concurrency and backpressure

- Collection runs in a single dedicated thread that is the sole mutator of the
  telemetry engine; connecting or disconnecting clients never restart
  collection or reset statistics.
- Each client receives from a bounded, drop-on-overflow queue. A slow or
  abandoned client is simply left behind and can never block collection or
  accumulate an unbounded backlog.

## Security

- The dashboard issues no mutating calls; it cannot load or unload models or
  change Ollama configuration.
- Bind to `127.0.0.1` unless exposure is intentional.
- No credentials are read, stored or displayed.


### History key and chart sections

The sidebar explains observed, reconstructed and carried-forward (LOCF) samples,
retained context, known zero, unknown and unfilled history. The Legend control
toggles both this key and chart legends. Throughput LOCF does not hide retained
context. Collapse a chart with its heading; expand it with its Expand button.
CSV and JSON exports use the currently displayed chart time window.
The stream status is separate from Ollama availability; a connected dashboard
can correctly show Ollama offline. Reconnection replaces history with the
server's current retained buffer.

Use `olmon --web --open-browser` to open the local dashboard once the server
has bound its listening sockets. The default `--web` command opens no browser;
`--open-browser` alone is rejected. For persistent Apps/Desktop shortcuts,
see [launcher maintenance](../utils/README.md).
