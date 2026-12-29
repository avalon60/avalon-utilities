# Infer Insights — OlMon and GufoMon

The `infer-insights` distribution ships two read-only Linux monitors for local
LLM servers over one shared telemetry core:

- **OlMon** monitors [Ollama](https://ollama.com): a rich terminal dashboard
  and an optional browser dashboard showing loaded models, inference
  throughput, prompt-evaluation (prefill) rates, estimated context
  utilisation and system resources.
- **GufoMon** monitors the [Gufo](https://github.com/gufo-ai) inference
  server: the same dashboards, driven by Gufo's read-only HTTP metrics.
  See [GufoMon](#gufomon--gufo-monitor) below.

Neither monitor ever sends inference requests, loads or unloads models, or
changes the monitored server's configuration.

*From the workshops of Avalon's Software Emporium.*

Author: Clive Bostock

## Screenshots

### OlMon

#### Terminal dashboard

![OlMon terminal dashboard (expanded view)](docs/images/olmon-tui-expanded.png)

#### Web dashboard

![OlMon web dashboard (detailed view)](docs/images/olmon-web-detailed.png)

### GufoMon

#### Terminal dashboard

![GufoMon terminal dashboard with server statistics](docs/images/GufoMon-tui1.png)

#### Web dashboard

![GufoMon web dashboard in detailed view with side-by-side charts](docs/images/GufoMon-web1.png)

![GufoMon web dashboard in compact view with stacked charts](docs/images/GufoMon-web2.png)

![GufoMon web dashboard with the chart legend open](docs/images/GufoMon-web3.png)

## Contents

- [Features](#features)
- [Requirements and installation](#requirements-and-installation)
- [Quick start](#quick-start)
- [Command-line options](#command-line-options)
- [Terminal dashboard reference](#terminal-dashboard-reference)
- [Web dashboard](#web-dashboard)
  - [Run OLMON as a systemd user service](#run-olmon-as-a-systemd-user-service)
- [GufoMon — Gufo monitor](#gufomon--gufo-monitor)
  - [Monitoring a remote server](#monitoring-a-remote-server)
  - [GufoMon topology examples](#gufomon-topology-examples)
  - [GufoMon menu launchers and shared dashboards](#gufomon-menu-launchers-and-shared-dashboards)
  - [GufoMon command-line options](#command-line-options-1)
  - [GufoMon limitations](#gufomon-limitations)
- [Architecture](#architecture)
- [Project layout](#project-layout)
- [Testing](#testing)
- [Packaging and release](#packaging-and-release)
- [Security](#security)
- [Limitations and out-of-scope](#limitations-and-out-of-scope)
- [Troubleshooting](#troubleshooting)
- [Licence](#licence)
- [Maintenance utilities](#maintenance-utilities)

## Features

- **Terminal dashboard** — a colour or monochrome, width-aware TUI. Requires
  only the Python standard library; no third-party dependencies.
- **Web dashboard** — an optional browser view (FastAPI + Uvicorn + WebSocket)
  with three synchronised history charts rendered by a locally bundled ECharts.
  No internet connection is needed at runtime.
- **Shared telemetry core** — API polling (Ollama and Gufo), journal
  following, request tracking, prefill reconstruction, LOCF, context
  estimation and history management are implemented once and consumed by both
  presentations, so the terminal and web views stay consistent.
- **Honest unknowns** — unknown, zero, carried-forward and reconstructed
  values are kept explicitly distinct in both the terminal and the web view.
- **Configurable history retention** — bounded, in-memory history with a
  time ceiling (default 24 h / 86400 s).
- **Optional web dependencies** — the terminal never requires the web stack;
  web mode is an installable extra.

## Requirements and installation

- Linux, Python 3.9 or later.
- For OlMon, a reachable Ollama HTTP API; for GufoMon, a reachable Gufo HTTP
  server (`/health`, `/v1/models`, `/props` and the Prometheus `/metrics`
  scrape).
- For OlMon inference telemetry, a local `ollama` systemd unit and permission
  to read its journal. GufoMon needs no journal access.
- Optional NVIDIA `nvidia-smi` or AMD DRM/sysfs GPU statistics.

The distribution name is **`infer-insights`**. The OlMon command and Python
module are both `olmon`; GufoMon adds the `gufomon` command.
The [`olmon` distribution on PyPI](https://pypi.org/project/olmon/)
belongs to a different Ollama monitor. Use a dedicated virtual environment
to avoid conflicts. If upgrading an existing OlMon environment, remove the
previous distribution first with `python -m pip uninstall avalon-olmon`
or `python -m pip uninstall olmon`, depending on which you installed.

```bash
mkdir -p ~/Apps
python3 -m venv ~/Apps/infer-insights-env
source ~/Apps/infer-insights-env/bin/activate
```

In a new shell, run `source ~/Apps/infer-insights-env/bin/activate` before
using `olmon`, `gufomon` or `launcher-setup`. This environment is shared by
both monitors. If you already use a different environment, you can continue
to use it by activating it or invoking its commands by full path.

### Install from PyPI

Once `infer-insights` is published, choose one of these commands:

```bash
# Terminal dashboard only (Python standard library)
python -m pip install infer-insights

# Terminal and web dashboards
python -m pip install "infer-insights[web]"
```

The `[web]` extra adds FastAPI and Uvicorn. You can add web support later
by running the second command in the same environment.

### Install from a local wheel

On Linux, the setup utility creates or updates `~/Apps/infer-insights-env`
with the web dependencies included:

```bash
./utils/setup.sh /path/to/infer_insights-0.5.1-py3-none-any.whl
./utils/setup.sh -f /path/to/infer_insights-0.5.1-py3-none-any.whl # Force reinstall
~/Apps/infer-insights-env/bin/olmon --web --open-browser
```

For a build of `infer-insights`, run one of these commands from the directory
containing the wheel. Substitute the filename for your version.

```bash
# Terminal only
python -m pip install ./infer_insights-0.4.0-py3-none-any.whl

# Terminal and web dashboards
python -m pip install "./infer_insights-0.4.0-py3-none-any.whl[web]"
```

### Install from source

From the `infer-insights/` directory containing `pyproject.toml`, run one of these
commands in an activated virtual environment:

```bash
# Terminal only
python -m pip install .

# Terminal and web dashboards
python -m pip install ".[web]"

# Editable development installation with both dashboards and test tools
python -m pip install -e ".[web,dev]"
```

## Quick start

```bash
olmon                                  # Terminal dashboard (default host)
olmon -i 2 -n 20                       # Two-second refresh, twenty samples
olmon --host zen:11434                 # Select an API endpoint
olmon --no-locf --no-legend            # Hide held samples and the legend

olmon --web                            # Web dashboard on http://127.0.0.1:8765
olmon --web --open-browser             # Open the dashboard after startup
olmon --web --host 127.0.0.1:11434    # Explicit local Ollama API endpoint
olmon --web --bind 0.0.0.0 --port 8765 # Bind to another interface
```

To run `python -m olmon`, use the installed package:

```bash
python -m olmon --help
```

Run OLMON on the machine hosting Ollama for complete inference and resource
telemetry. For example `ssh zen` then `olmon`.

## Command-line options

```text
usage: olmon [-h] [-i INTERVAL] [-n ITERATIONS] [--host HOST]
             [--stale-after STALE_AFTER] [--no-locf] [--no-legend]
             [--version] [--web] [--open-browser] [--bind BIND] [--port PORT]
             [--history-retention HISTORY_RETENTION]
```

| Option | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | Show the extended help (dashboard reference, legend, LOCF, keyboard controls, examples), then exit. |
| `-i`, `--interval SECONDS` | 5 | Positive finite refresh delay in seconds; fractional values accepted. |
| `-n`, `--iterations COUNT` | Unlimited | Exit after the specified positive integer number of display iterations. |
| `--host HOST` | Auto-detected | Ollama HTTP(S) address, optionally including a port; no URL path. |
| `--stale-after SECONDS` | Unlimited | Positive finite maximum age for eligible throughput holds. Omit for unlimited holding. |
| `--no-locf` | Off | Start with held throughput samples hidden. |
| `--no-legend` | Off | Start with the chart legend hidden. |
| `--version` | — | Print the OLMON version and exit. |
| `--web` | Off | Launch the optional web dashboard instead of the terminal. |
| `--open-browser` | Off | Open the dashboard after the web server starts; requires `--web`. |
| `--bind ADDRESS` | 127.0.0.1 | Web server listening address. |
| `--port PORT` | 8765 | Web server listening port (1–65535). |
| `--history-retention SECONDS` | 86400 | Maximum retained web history in seconds. |

Host discovery checks `OLLAMA_HOST`, then the local
`/etc/systemd/system/ollama.service` and its drop-in configuration files, then
falls back to `127.0.0.1:11434`. A missing scheme is treated as HTTP. Wildcard
bind addresses are normalised to localhost.
When an Ollama host has no explicit port, OLMON uses port `11434`. Specify
the port in `--host` or `OLLAMA_HOST` when Ollama listens on another port.

## Terminal dashboard reference

### Header and service status

| Field | Meaning |
| --- | --- |
| OLMON / hostname | Host on which the monitor runs, not necessarily the API host. |
| Clock | Local time on the monitor host. |
| Ollama | Version returned by `/api/version`. |
| URL | Configured Ollama API address. |
| Refresh | Configured delay between display iterations. |
| Sample | Display iteration number since launch. |
| ONLINE / OFFLINE | Whether `/api/ps` returned a usable response. |

The activity status is inferred from journal events and loaded models:

| Status | Meaning |
| --- | --- |
| Loading model | No model listed and a recent loading message was observed. |
| No model loaded | API reachable but no loaded models listed. |
| Processing prompt | A tracked request is in the prompt phase. |
| Generating | A tracked request has recent generation telemetry. |
| Generation quiet; possible stall | Generation was observed but recent samples are missing. This is not proof of a stall. |
| Activity unknown | Insufficient journal evidence to establish activity. |
| Idle / activity unknown | No tracked prompt or generation request is active; idle is inferred, not guaranteed. |
| Ollama unavailable | API unavailable or response invalid. |

### Loaded models

| Field | Meaning |
| --- | --- |
| Model name | Name/tag returned by `/api/ps`. |
| Quant. | Quantisation level, such as Q4_K_M. |
| Loaded | Reported model size in binary units (GiB, MiB). |
| Allocation | GPU share of reported model size (`size_vram / size`), with the remainder shown as CPU. Not GPU utilisation. |
| Context | Configured context capacity in tokens. |
| Used | Estimated occupied tokens from attributable runner positions, with percentage of capacity. |
| Last used | Retained context estimate, not a live measurement. |
| Keep-alive | Time remaining until the API's reported model expiry, clamped to zero. |

Context estimates come from runner messages, not a direct KV-cache occupancy
counter. A model-specific estimate is only associated when exactly one model is
loaded and the reported capacity matches. A `~` prefix indicates an estimate.
Context is not equivalent to physical GPU memory usage.

During prefill, cache trace and restored-checkpoint positions include the retained
prefix. An explicit zero can establish an uncached baseline; OLMON then adds newly
processed tokens once. A first received nonzero cache trace cannot prove a
prefix because initial records may be missing. Restored checkpoint positions
remain source-time evidence; the runner may adjust the prefix before processing.
Otherwise compatible rounded progress and the planned prompt length provide an
approximate position (rounding uncertainty is up to 0.5% of prompt length).
A prompt header alone gives no occupancy; progress `1.00` alone does not confirm
completion. Decode confirms the full prompt baseline. Generation adds cumulative
counter deltas once; a quantified context shift rebases the remaining occupancy.
Unquantified resets, conflicting counters and broken attribution leave gaps.

Fresh context estimates use the existing history quality `calculated` and solid
blue. Retained estimates use `carried_forward` and dashed blue in the browser
(dim blue in the terminal). Directly established empty positions use `zero`;
rounded progress `0.00` cannot confirm zero. Delayed journal records correct
history at source timestamps; they do not turn an old estimate into a fresh one.
Historical context labelled `observed` remains readable for compatibility.
Model headers retain `estimated`, `retained` and `unknown`. JSON and CSV retain
all field names, token counts and percentage units. Retrospective prefill
averages use `reconstructed`; missing occupancy is never interpolated.

### Inference / token generation

Inference is the process of evaluating a prompt and generating output. The
journal follower identifies requests by runner stream (or PID fallback), slot
and task. Active requests are shown individually; when none are active, the
most recently updated tracked request is shown if available.

| Field | Meaning |
| --- | --- |
| Journal | Follower status: following, unavailable, stopped or permission denied, or overflow with events lost. |
| Runner / Slot / Task | Identifiers used to distinguish inference requests. |
| State | Prompt, generating, complete or unknown, with a freshness label. |
| CURRENT | Recent short-window generation rate (`tg_3s`) in tokens per second (t/s). |
| LAST RATE | Last short-window generation rate when it is no longer fresh. |
| 60s OBSERVED | Difference in generated token counts divided by elapsed time across retained samples around the last 60 seconds. Requires at least two usable samples; not a fixed 60-second average including idle time. |
| REQUEST AVG | Runner-reported generation average (`tg`), updated by final evaluation timings when available. |
| PEAK | Highest observed short-window generation rate since launch or reset. |
| Tokens | Generated token count reported for the request. |
| Duration | Elapsed time since the observed task start, while incomplete. Not pure decode duration. |
| Last generation | Age of the last incremental generation observation. |
| Request context | Estimated prompt plus generated tokens, with capacity and utilisation meter. |

A generation observation is considered fresh for the status and CURRENT display
for up to `max(15, 3 * interval)` seconds. This is independent of the chart
LOCF threshold.

### Prefill / prompt evaluation

Prefill processes input tokens and prepares the attention cache before output
generation (decode). Prefill throughput and decode throughput measure different
operations and should not be treated as interchangeable.

| Field | Meaning |
| --- | --- |
| LIVE EST. | Estimated prefill rate from successive incremental prompt-processing counters and journal timestamps, if supported by the runner. |
| REPORTED AVG | Average prefill rate from the runner's prompt evaluation timing summary. |
| PEAK OBSERVED | Highest incremental prefill estimate or reported average since launch or reset. |
| Evaluated | Prompt token count in the timing summary. |
| Prefill time | Prompt evaluation duration in seconds. |
| Prompt position | Latest attributable prompt occupancy estimate, including cached tokens; rounded progress may make this approximate. |

The average prefill rate is approximately evaluated tokens divided by prefill
seconds. For example, 14,905 tokens in 41.12 seconds is about 362.5 t/s.

A timing summary may only arrive after output generation completes. LIVE EST.
can therefore remain N/A even while prompt processing is taking place. The
monitor does not directly measure cache hits, cache reuse percentages or time to
first token.

### History charts

The three rows share a timeline, oldest on the left and newest on the right.
Up to 60 samples are retained for the terminal; narrow terminals show fewer. At
the default five-second refresh delay, this represents roughly five minutes.

| Row | Meaning | Scale |
| --- | --- | --- |
| Generation rate | Generation throughput; sums tracked generating requests when usable rates are available. | Zero to the highest displayed rate (minimum upper bound 1 t/s). |
| Prefill rate | Prefill observations, held values and reconstructed averages. | Independent zero-based scale. |
| Context usage | Estimated context utilisation; highest available active request estimate, or retained single-model estimate. | Adaptive percentage range based on visible estimates, minimum span 0.2 percentage points. |

Because context is zoomed into the observed range, a tall blue bar does not
necessarily mean the context is nearly full. Compare the numerical percentage
and the range label.

### Colours and symbols

| Appearance | Meaning |
| --- | --- |
| Green bar | Generation throughput observation. |
| Yellow/amber bar | Prefill throughput observation. |
| Purple bar (`r` without colour) | Retrospectively reconstructed prefill average. |
| Dimmed green bar | Held generation (LOCF). |
| Dimmed yellow/amber bar | Held prefill (LOCF). |
| Blue bar | Current context estimate. |
| Dimmed blue bar | Estimated context (LOCF): last retained estimate, not a fresh measurement. |
| `?` | No usable measurement for that sample. Not a value returned by Ollama and not necessarily inactivity. |
| `_` | Zero throughput inferred from tracked phase or idle state; also used for zero context on a zero-based scale. |
| `~` | LOCF chart sample when colour is disabled; before a model Used figure it denotes an estimate, and before the history percentage it denotes a retained or no-longer-current estimate. |
| Blank (`[ ]` in legend) | History not yet populated. |

Colour is disabled for non-interactive output, `TERM=dumb`, or when `NO_COLOR`
is set. The legend appears below the history charts by default; press `H` to
toggle it, or launch with `--no-legend`.

### LOCF (Last Observation Carried Forward)

LOCF retains an eligible last throughput observation when a fresh measurement is
unavailable. It is enabled by default with no time limit. Held observations are
visually distinct from fresh measurements; they are not proof of ongoing
throughput.

The implementation remains phase-aware. Known zero values and unavailable
API/journal boundaries can interrupt prefill carry-forward. Press `L` to toggle
the visibility of held throughput samples without clearing history, or start
with `--no-locf`. Context retention is independent of this setting and of
`--stale-after`. An explicit finite `--stale-after` limits eligible holds by age.

### Why question marks appear

A `?` is an unknown sample, not a zero. It can appear before the first
observation, during prefill when incremental counters are unavailable, when a
throughput hold expires, when LOCF is disabled, or when telemetry is
unavailable. `N/A` in numerical fields likewise indicates unavailable
information.

### How the history measurements are timed

**Prefill** measures active-phase throughput. An observed rate divides the
change in the prompt counter by the elapsed journal time between observations.
A reconstructed value uses the runner's average over the associated prompt
evaluation. An operation that processed 160 tokens in two seconds has an
average of 80 tokens/s even when the monitor samples every five seconds.

A prefill bar is labelled with the end of its sampling interval. A verified
measurement span can contribute if it overlaps the interval, even if the
operation begins and ends between refreshes. A reconstructed bar can precede
an observed bar when the early interval has sufficient evidence for an
operation average and lacks a direct observation. Fresh observations and
known zeros take precedence.

When one operation has several eligible counter spans, retrospective placement
uses the latest span. Where several operations could explain one otherwise
unresolved bar, the monitor leaves the reconstruction unassigned. A reported
average cannot seed carried-forward throughput. Live holds depend on the
active operation and the age of its source observation.

**Generation** uses the runner's current rolling rate. The reported request
average and the monitor's counter-derived rolling statistic describe different
spans. The chart retains the provenance of current and carried-forward rates.

**Context utilisation** is a point-in-time estimate from the latest attributable
token position and context capacity. A retained estimate has carried-forward
quality and is independent of the throughput LOCF display control.
When the runner supplies a prompt length but no absolute position, OLMON
estimates context from the prompt length plus generated tokens once decoding
starts. This estimates the request's context rather than measuring the KV cache.
Recognised context resets and compaction invalidate that estimate.

Journal timing and operation identity determine which history samples can be
updated. A delayed batch can correct retained history at the original sample
times. OLMON requires compatible local boot and service invocation metadata.
Missing or ambiguous timing, identity or counters can leave gaps, as can the
expiry of evidence outside the retained replay window.

### System resources

| Field | Meaning |
| --- | --- |
| CPU | System-wide utilisation from successive `/proc/stat` readings. First reading may be N/A. |
| System RAM | Used memory estimated as MemTotal minus MemAvailable, with total and percentage. |
| NVIDIA GPU | GPU utilisation and temperature from `nvidia-smi`, when available. |
| GPU VRAM | NVIDIA used and total VRAM, with percentage. |
| AMD card | GPU busy percentage and temperature from DRM/sysfs where available. |
| GPU VRAM | AMD reported used and total dedicated VRAM, with percentage. |
| GPU GTT (system) | AMD GTT usage: system memory mapped for GPU access, reported when the kernel exposes it. On unified-memory APUs (for example Strix Halo) most GPU working sets live here, so this reading matters more than the small dedicated VRAM reservation. |

Meters are blue below 80%, amber from 80% and red from 95%. GPU and CPU
statistics describe the monitor host, not necessarily the API host. AMD unified
memory can overlap system RAM; do not add the displayed totals to calculate
physical memory usage.

### Keyboard controls

| Key | Action |
| --- | --- |
| Q | Quit. |
| R | Reset tracked requests, history, context estimates and throughput peaks. Does not reset Ollama or unload models. |
| L | Toggle throughput LOCF display without discarding history. |
| H | Toggle chart legend without discarding history. |
| Ctrl+C | Exit and restore terminal state. |

## Web dashboard

`olmon --web` starts a read-only browser dashboard on the same telemetry core.
It binds to `127.0.0.1` by default. Open `http://127.0.0.1:8765` in a browser.

- Live updates over a WebSocket stream; the page reconnects automatically.
- Three synchronised history charts (generation, prefill, context) rendered with
  a locally bundled ECharts — no internet dependency. Dark tooltips show the
  timestamp, series colour, value and measurement quality.
- **Side by side** shows all three charts in one row when the chart area is
  wide enough. Narrower screens stack them automatically. The preference
  survives reload and works with both **Compact** and **Detailed**.
- Overview, loaded models, request, prefill and status panels.
- Time-range selection (5 m / 15 m / 1 h / 6 h / 24 h), live/pause, and
  LOCF/legend/adaptive-context toggles.
- Generation and prefill bars and context lines distinguish observed,
  carried-forward and reconstructed samples. Unknown values remain gaps;
  the throughput LOCF toggle does not hide retained context.
- The mouse wheel zooms the time axis while the pointer is over a chart;
  dragging the plot pans it. The **Shared time range** navigator beneath the
  charts adjusts all three together. **Live** returns to the latest view.
- CSV and JSON export of samples in the visible time window.

Web mode requires the [`web` extra](#requirements-and-installation). Keep the
dashboard off untrusted networks. See [docs/web-dashboard.md](docs/web-dashboard.md) for
the endpoint reference and dashboard behaviour.

### Run OLMON as a systemd user service

On a Linux desktop with systemd, run the web server as a user service so it
keeps running when you close the browser. The desktop launcher below starts the
service if needed, waits for the dashboard to respond, then opens it in your
default browser. `Terminal=false` keeps the launch from opening a terminal
window.

Install OLMON with the `[web]` extra as described in
[Requirements and installation](#requirements-and-installation). The unit
below assumes the executable is at `~/Apps/infer-insights-env/bin/olmon`. If you installed
it elsewhere, use the full path returned by `command -v olmon`. Stop any
manually started OLMON web server using port 8765 before starting the service.

Run the following commands from your desktop account to create and start the
user unit.

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/olmon.service <<'EOF'
[Unit]
Description=OLMON web dashboard

[Service]
Type=exec
ExecStart=%h/Apps/infer-insights-env/bin/olmon --web --bind 127.0.0.1 --port 8765
Restart=on-failure
RestartSec=5s

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user start olmon.service
```

To start the service automatically when your user session starts, run
`systemctl --user enable olmon.service`. Use these commands to check its
status and follow its logs.

```bash
systemctl --user status olmon.service
journalctl --user -u olmon.service -f
```

#### Add a terminal-free desktop launcher

The launcher uses Bash, `curl` and `xdg-open`. Run these commands from the
same desktop account to create the launcher and its Apps menu entry.

```bash
launcher_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$HOME/.local/bin" "$launcher_dir"

cat > "$HOME/.local/bin/olmon-dashboard.sh" <<'EOF'
#!/usr/bin/env bash
# Author: Clive Bostock
# Date: 22-Dec-2026
# Description: Open OLMON after the user service is ready.
# Purpose: Launch the web dashboard from the desktop.
# Usage: olmon-dashboard.sh http://127.0.0.1:8765/
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
set -euo pipefail

url="${1:-http://127.0.0.1:8765/}"
systemctl --user start olmon.service
for attempt in {1..30}; do
    if curl --fail --silent --max-time 1 --output /dev/null "$url"; then
        exec xdg-open "$url"
    fi
    sleep 1
done
printf 'OLMON did not respond. Check journalctl --user -u olmon.service.\n' >&2
exit 1
EOF

chmod +x "$HOME/.local/bin/olmon-dashboard.sh"
cat > "$launcher_dir/olmon-dashboard.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=OLMON Dashboard
Exec="$HOME/.local/bin/olmon-dashboard.sh" http://127.0.0.1:8765/
Terminal=false
Categories=Utility;
EOF
```

Open **OLMON Dashboard** from the Apps menu. To stop the background server,
run `systemctl --user stop olmon.service`.

#### Bind to a LAN address

If `192.168.1.3` is assigned to the machine running OLMON, replace the unit's
`ExecStart` line with the following.

```ini
ExecStart=%h/Apps/infer-insights-env/bin/olmon --web --bind 192.168.1.3 --port 8765
```

Run `systemctl --user daemon-reload` and
`systemctl --user restart olmon.service`, then change the URL at the end of
the desktop entry's `Exec` line to `http://192.168.1.3:8765/`. This changes the
dashboard's listening address. The monitored Ollama API address is controlled
by `--host`. Use a trusted LAN and restrict access to the dashboard port.

## GufoMon — Gufo monitor

GufoMon is the second application in the `infer-insights` distribution. It
monitors a [Gufo](https://github.com/gufo-ai) inference server through its
read-only HTTP surface (`/health`, `/v1/models`, `/props` and the Prometheus
`/metrics` scrape) and presents the same terminal and web dashboards as
OlMon: history charts, served-model information, throughput, context
utilisation and a Gufo-specific statistics panel.

GufoMon shares the package, virtual environment and web infrastructure with
OlMon; the `olmon` entry point and OlMon behaviour are unchanged.

### Monitoring a remote server

GufoMon can collect Gufo inference telemetry from a remote server using
`--host` or `GUFO_HOST`, provided its `/health`, `/v1/models`, `/props` and
`/metrics` endpoints are reachable. It does not read Gufo journals. Rates
derived from counter changes need at least two successful polls.

CPU, RAM and GPU readings describe the machine running GufoMon, not the
remote Gufo server. Run GufoMon on the Gufo host if you need that host's
resource readings. In contrast, OlMon's inference telemetry also depends on
the local Ollama journal, so run OlMon on the Ollama host for complete
inference telemetry.

### Quick start

```bash
gufomon                                   # Terminal dashboard (default host)
gufomon -i 2 -n 20                        # Two-second refresh, twenty samples
gufomon --host zen:8080                   # Monitor another Gufo instance
gufomon --no-locf --no-legend             # Hide held samples and the legend

gufomon --web                             # Web dashboard on http://127.0.0.1:8766
gufomon --web --open-browser              # Open the dashboard after startup
gufomon --web --host zen:8080             # Monitor another Gufo instance
gufomon --web --port 8767                 # Run beside OlMon on one host
```

Web mode needs the same [`web` extra](#requirements-and-installation) as
OlMon; the terminal needs only the standard library.

### GufoMon topology examples

These examples use Zen (`192.168.1.3`) for Gufo, a desktop
(`192.168.1.7`) for the browser, and port `8080` for Gufo's HTTP service.
Replace these addresses and ports with your own. Install `infer-insights[web]`
on the machine that runs GufoMon. The `launcher-setup` commands below create
or update a menu entry on the machine where they are run; selecting that entry
performs the stated action.

`--host` identifies the **Gufo telemetry source**. `--bind` and `--port`
control where the **GufoMon web server** listens. `--site` tells a menu
entry to open an **already-running GufoMon dashboard**. An address beginning
with `127.0.0.1` refers to the machine making that connection; it is not a
network address for other machines.

#### Gufo and GufoMon on the desktop

Gufo and GufoMon both run on the desktop; the browser connects locally:

```text
Browser → GufoMon 127.0.0.1:8766 → Gufo 127.0.0.1:8080
```

On the desktop, configure and select **GufoMon (Web)**:

```bash
launcher-setup add gufomon --host 127.0.0.1:8080 --bind 127.0.0.1 --port 8766
```

Open `http://127.0.0.1:8766/` if the app window does not open. This example
requires Gufo to be running on the desktop at port 8080.

#### Gufo on Zen, GufoMon on the desktop

GufoMon and the browser run on the desktop; GufoMon collects metrics from Zen:

```text
Desktop browser → desktop GufoMon 127.0.0.1:8766 → Zen Gufo 192.168.1.3:8080
```

On the desktop, configure and select **GufoMon (Web)**:

```bash
launcher-setup add gufomon --host 192.168.1.3:8080 --bind 127.0.0.1 --port 8766
```

The dashboard is at `http://127.0.0.1:8766/` on the desktop. The desktop must
be able to reach Gufo on Zen, including its `/health`, `/v1/models`, `/props`
and `/metrics` endpoints. CPU, RAM and GPU readings describe the desktop,
where GufoMon runs.

#### Share a GufoMon server running on the desktop

Gufo remains on Zen. GufoMon runs on the desktop and serves several browsers:

```text
Browser(s) → desktop GufoMon 192.168.1.7:8766 → Zen Gufo 192.168.1.3:8080
```

On the desktop, configure and select **GufoMon (Web)**:

```bash
launcher-setup add gufomon --host 192.168.1.3:8080 --bind 192.168.1.7 --port 8766
```

While GufoMon is running, open `http://192.168.1.7:8766/` from the desktop
or another authorised machine. The listening address must belong to the
desktop, and its firewall must allow the other machines to reach the port.
Restrict access to a trusted network; the dashboard has no built-in login.

#### Gufo and a shared GufoMon server on Zen

GufoMon runs alongside Gufo on Zen. The desktop opens its dashboard remotely:

```text
Desktop browser → Zen GufoMon 192.168.1.3:8766 → Zen Gufo 127.0.0.1:8080
```

On Zen, start GufoMon and leave it running, or arrange for a service manager
to start it:

```bash
gufomon --web --host 127.0.0.1:8080 --bind 192.168.1.3 --port 8766
```

On a Linux desktop, configure a menu entry to open that running dashboard:

```bash
launcher-setup add gufomon --site http://192.168.1.3:8766/
```

Selecting the entry opens the site; it does not start GufoMon on Zen. Other
authorised browsers can use the same URL. Zen's firewall must permit access
to port 8766. Restrict access to a trusted network; the dashboard has no
built-in login. CPU, RAM and GPU readings describe Zen in this topology.

For each topology, GufoMon must be able to reach Gufo, and only one process
can listen on a given address and port at a time. Closing a dashboard window
does not stop its GufoMon server. On Linux, selecting a local GufoMon web menu
entry again reopens the existing dashboard if it monitors the same Gufo
endpoint. If the port belongs to another service or Gufo target, the launcher
reports a conflict; choose a different port or stop the other service.

### GufoMon menu launchers and shared dashboards

There are two separate addresses in a web dashboard setup:

- **Gufo service:** the inference server that GufoMon polls, for example
  `http://192.168.1.3:8080` on Zen.
- **GufoMon web server:** the process that collects telemetry and serves the
  dashboard to browsers. When started on your desktop, its default address is
  `http://127.0.0.1:8766` on that desktop.

To start GufoMon on your desktop from the applications menu and monitor Gufo
on Zen, install or update the GufoMon web entry with the Gufo address:

```bash
launcher-setup add gufomon --host 192.168.1.3:8080
```

To choose the local GufoMon web server's listening address and port, add
`--bind` and `--port`, for example:

```bash
launcher-setup add gufomon --host 192.168.1.3:8080 --bind 127.0.0.1 --port 8767
```

These options configure GufoMon's web server; `--host` still selects Gufo's
telemetry endpoint. On Linux the launcher opens the dashboard in a Google
Chrome or Chromium app window without browser tabs. Install one of these
browsers to use the GufoMon web launcher. A wildcard bind listens on network
interfaces, so restrict access to a trusted network.

To keep separate menu entries for different Gufo hosts, give each entry a
`--hostname` label and select its telemetry address with `--host`:

```bash
launcher-setup add gufomon --hostname zen --host 192.168.1.3:8080 --port 8766
launcher-setup add gufomon --hostname atlas --host 192.168.1.4:8080 --port 8767
launcher-setup status gufomon --hostname zen
launcher-setup remove gufomon --hostname zen
```

The entries appear as **GufoMon (Web) (zen)** and **GufoMon (Web) (atlas)**.
The label identifies the menu entry; it does not select the telemetry host.
It is case-sensitive and must contain 1–63 letters, digits, dots, underscores
or hyphens, starting with a letter or digit. Supply the same label to check,
repair or remove that entry. Omitting `--hostname` addresses the original
unnamed entry; bulk status and removal without a label cover unnamed entries
only. Named terminal entries also use `--hostname`. If web monitors run at the
same time, choose a different local `--port` for each one.

Select **GufoMon (Web)** in the applications menu. The entry starts GufoMon
locally with that `--host` and opens its dashboard. The desktop must be able
to reach Gufo's endpoints on Zen. The menu entry does not start Gufo itself.
Closing the browser leaves GufoMon running. To configure a named terminal
entry for Zen, use:

```bash
launcher-setup add gufomon-tui --hostname zen --host 192.168.1.3:8080
```

Do not add `--port` or `--bind` to the terminal command: those options configure
the GufoMon web server, which the terminal dashboard does not start. The
`:8080` in `--host` is the Gufo service port and is still required here.
The selected host is kept
when the entry is checked or repaired; pass a new host to change it. Without
a host override, GufoMon uses `GUFO_HOST` or its local default as described
below.

Alternatively, multiple browsers can share one already-running GufoMon web
server. For example, start it on Zen with its web server listening on Zen's
LAN address, then use `http://192.168.1.3:8766/` in each browser. On Linux,
create a menu entry that opens that existing dashboard with:

```bash
launcher-setup add gufomon --site http://192.168.1.3:8766/
```

`--site` is the **GufoMon dashboard URL**; it opens the browser and does not
start GufoMon. Something else must start and maintain that server. By default,
GufoMon binds to loopback (`127.0.0.1`), so other machines cannot reach it;
set `--bind` to an appropriate reachable address and allow access through any
firewall when sharing it. Restrict access to a trusted network. Supplying
`--host` or `--site` replaces the other mode for that menu entry. See the
[menu launcher guide](utils/README.md#application-menu-launchers) for
platform details and entry management.

### Command-line options

`gufomon` is a single combined command like `olmon`: the terminal dashboard
runs by default and `--web` launches the browser dashboard. It reuses
OlMon's option names with identical semantics, plus Gufo-specific defaults:

| Option | Default | Description |
| --- | --- | --- |
| `-h`, `--help` | — | Show the extended help (options, telemetry rules, keyboard controls, examples), then exit. |
| `--version` | — | Print the GufoMon version and exit. |
| `--host HOST` | `GUFO_HOST`, then `http://127.0.0.1:8080` | Gufo HTTP(S) address, optionally including a port; no URL path. Run one monitor per Gufo instance to cover several ports. |
| `-i`, `--interval SECONDS` | 5 | Positive finite refresh delay in seconds. |
| `-n`, `--iterations COUNT` | Unlimited | Exit after the given number of display iterations (terminal mode). |
| `--stale-after SECONDS` | Unlimited | Positive finite maximum age for carried-forward throughput holds. |
| `--no-locf` / `--no-legend` | Off | Start with held samples or the legend hidden (terminal mode). |
| `--web` | Off | Launch the web dashboard instead of the terminal. |
| `--bind ADDRESS` / `--port PORT` | 127.0.0.1 / 8766 | Web server listening address and port (1–65535). Port 8766 keeps GufoMon beside OlMon's 8765. |
| `--open-browser` | Off | Open the dashboard once the web server is ready; requires `--web`. |
| `--history-retention SECONDS` | 86400 | Maximum retained web history in seconds. |

If neither `--host` nor `GUFO_HOST` is set, GufoMon connects to
`http://127.0.0.1:8080`. If a supplied host omits a port, GufoMon uses the
HTTP or HTTPS scheme's default port; include `:8080` explicitly when needed.

### Telemetry and integrity

- **Rates are measured, not copied.** Generation and prefill rates come from
  deltas of Gufo's cumulative token counters over each poll interval. The
  server's between-request rate gauges are shown only as clearly labelled
  statistics because they are stale outside active requests.
- **Restarts are detected.** A counter decrease discards the affected deltas
  and re-baselines; a server restart is never plotted as a negative rate.
- **Context is labelled, and advertised is not effective.** The served
  model's capacity is shown twice over: the *advertised* capacity from the
  `/v1/models` entry and the *runtime* capacity the server actually runs
  with (`n_ctx` and the session count from `/props`). Utilisation comes
  solely from `llamacpp:kv_cache_usage_ratio`, which the server normalises
  by its own effective context; token estimates use the runtime capacity,
  never the advertised value, and stay unknown when `/props` is unavailable.
  The ratio measures in-flight tokens and excludes retained cache, so it
  understates true KV-cache residency. GufoMon never carries context
  forward: a gap means the ratio was unavailable, and history stores
  percentages only, so later capacity changes cannot rewrite samples.
- **Missing telemetry is never zero.** Unavailable values stay `N/A` with
  unknown quality; statistics rows are omitted entirely when their source
  metric is absent.
- **Server aggregates only.** Gufo exposes no per-request identity, so the
  workload view describes the whole server. Speculative-decoding acceptance,
  queue, latency-histogram and per-session statistics appear in the Server
  statistics panel; histogram means are cumulative since server start.
- **Read-only.** GufoMon issues only GET requests. It cannot start, stop,
  reconfigure or unload the monitored server.

Gufo does not report its version over HTTP, so the version stays `Unknown`.
See [docs/gufomon-telemetry.md](docs/gufomon-telemetry.md) for the full
metric mapping and quality rules, and
[docs/gufomon-discovery.md](docs/gufomon-discovery.md) for the telemetry
survey behind this design.

### GufoMon limitations

- No per-request tracking: requests are server aggregates.
- The `/v1/models` list is server configuration, not load state;
  quantisation, size and keep-alive are not exposed and stay `N/A`. The
  advertised capacity there may not reflect a runtime override; `/props` is
  the authoritative source for the runtime capacity.
- Prefill is measured from counter deltas; Gufo reports no prompt averages,
  so the reconstructed-average series stays empty.
- History is transient and is not persisted across monitor restarts.

### Why does Qwen Code show a different context percentage?

Qwen Code measures usage against its own `contextWindowSize`. GufoMon shows
the share of Gufo's total runtime capacity occupied by active requests.
For example, with one session of 1,048,576 tokens, 200,000 active tokens
use **19.1%** of the server's capacity. The same token count fills **100%**
of a 200,000-token Qwen Code window.

To check the running server, open [Gufo's local `/props` endpoint](http://127.0.0.1:8080/props)
and look for `default_generation_settings.n_ctx` (tokens per session) and
`total_slots` (session count). Use your Gufo host and port if they differ.

If you use the local helper `set-gufo-context.py`, its `list` command shows
saved overrides. For systemd to apply them on each restart, the service's
`ExecStart` must launch Gufo through `set-gufo-context.py run MODEL_ID`.
A service that launches Gufo directly needs an explicit `--context` option
to override the model's native capacity.

## Architecture

Infer Insights shares its presentation layers between OlMon and GufoMon:

- **Core** (`olmon.core`) — presentation-independent: Ollama and Gufo API
  polling, Ollama journal following, resource collection, history, and
  telemetry engines that produce a typed `Snapshot`.
- **Terminal** (`olmon.terminal`) — composes a `Snapshot` into a width-aware
  TUI.
- **Web** (`olmon.web`) — a `TelemetryService` runs collection in a background
  thread and broadcasts to FastAPI HTTP/WebSocket endpoints and a bundled
  static dashboard.
- **CLI** (`olmon.cli`, `olmon.gufo_cli`) — parses arguments, validates
  configuration and runs the selected mode for each application.

GufoMon reuses the same layers through an adapter, not a fork:
`olmon.core.gufo_telemetry.GufoTelemetryEngine` produces the same typed
`Snapshot` structures as the Ollama engine, and `olmon.identity.AppIdentity`
carries each application's display strings. Presentation code never branches
on the engine type; entry points inject the engine and identity, and the
defaults reproduce OlMon behaviour exactly.

See [docs/architecture.md](docs/architecture.md) for the module map, data flow
and quality model.

## Project layout

```text
infer-insights/
├── pyproject.toml           # Packaging, extras, entry points
├── src/olmon/
│   ├── __init__.py          # __version__
│   ├── __main__.py          # python -m olmon
│   ├── cli.py               # OlMon argument parsing and mode dispatch
│   ├── gufo_cli.py          # GufoMon command line (gufomon)
│   ├── identity.py          # Per-application display identity objects
│   ├── config.py            # Argument types, config dataclasses, validation
│   ├── core/                # Shared, presentation-independent telemetry
│   │   ├── models.py        # Quality, Snapshot and typed records
│   │   ├── ollama_api.py    # Read-only /api/ps and /api/version
│   │   ├── gufo_api.py      # Read-only Gufo /health, /v1/models, /props, /metrics
│   │   ├── prometheus.py    # Minimal Prometheus text-format parser
│   │   ├── journal.py       # journalctl follower (bounded queue)
│   │   ├── resources.py     # CPU, RAM, NVIDIA, AMD readings
│   │   ├── history.py       # Bounded, time-retained sample buffer
│   │   ├── formatting.py    # size / duration / expiry formatters
│   │   ├── telemetry.py     # TelemetryEngine: requests, LOCF, reconstruction
│   │   └── gufo_telemetry.py # GufoTelemetryEngine: counter deltas, stats
│   ├── terminal/            # TUI presentation
│   │   ├── controls.py      # Keyboard handling
│   │   ├── dashboard.py     # Width-aware row composition
│   │   └── renderer.py      # Snapshot -> dashboard lines
│   └── web/                 # Optional web dashboard
│       ├── server.py        # create_app / serve
│       ├── service.py       # TelemetryService (collection thread, broadcast)
│       ├── routes.py        # /api/v1 HTTP endpoints
│       ├── websocket.py     # /api/v1/stream WebSocket
│       └── static/          # index.html, css, js, bundled echarts
└── tests/                   # pytest suite (no live Ollama/Gufo service or GPU required)
```

## Testing

The test suite runs without a live Ollama or Gufo service, a GPU or journal
access. The telemetry cores are exercised against stubbed API, journal and
resource sources.

```bash
# From the infer-insights directory in the source checkout
python -m pip install ".[dev,web]"
python -m pytest                        # expect 246 passed, 1 skipped
node --test tests/test_dashboard.cjs    # expect 18 passed, 0 failed (needs node)
```

Coverage spans the telemetry engine (quality classification, prefill
reconstruction, LOCF carry, chart rates, snapshots), the GufoMon engine
(counter-delta rates, restart discard, context labelling, statistics rows),
the pure helpers (models, formatting, history, configuration, the Prometheus
parser), both terminal renderers, and the web service, identity endpoint,
HTTP API, static assets and WebSocket stream. The GufoMon tests run against
a stubbed Gufo HTTP surface; no live service is required.

## Packaging and release

Infer Insights ships as a standard source distribution and wheel:

```bash
pip install build
python -m build                 # produces dist/infer_insights-0.4.0.tar.gz and .whl
```

The `olmon`, `gufomon` and `launcher-setup` console scripts are provided via the
`[project.scripts]` entry points. The web dashboard's static assets
(including the bundled ECharts) are included as package data.

Release builds use `utils/release_tools.py`, which rewrites this README's
relative image links to absolute URLs in the published metadata so screenshots
render on PyPI; see the [utility guide](utils/README.md) for details.

## Security

- **Read-only.** OLMON issues no mutating Ollama calls and GufoMon issues only
  GET requests; neither monitor can load or unload models or change the
  monitored server's configuration.
- **Localhost by default.** Web mode binds to `127.0.0.1`. Use `--bind` only
  when you intend to expose it, and prefer a trusted network.
- **No secrets in the repository.** Credentials and connection configuration are
  read from the environment or system configuration, never stored in source.

## Limitations and out-of-scope

- Journal parsing depends on runner message formats and may need updating for
  different Ollama versions or backends.
- History is transient and is not persisted across restarts.
- `--host` changes only the API endpoint; journal, CPU, RAM and GPU readings are
  still local. Run OLMON on the Ollama host for consistent telemetry.
- Multi-host aggregation and SQLite persistence are out of scope.

## Troubleshooting

| Symptom | Checks |
| --- | --- |
| OFFLINE | Check the Ollama service and API address; try `curl http://127.0.0.1:11434/api/ps`. |
| Journal unavailable or stopped | Check `journalctl -u ollama -n 20 --no-pager` and journal read permissions. |
| API online but inference N/A | Verify the journal belongs to the monitored server and emits supported runner messages. |
| Prefill question marks | Wait for a timing summary; incremental prefill counters may not be available. |
| Dimmed blue context bars or `~` prefix | The last estimate is retained or the latest sample is unknown; no current estimate is available. |
| Possible stall | Check last generation age and toggle LOCF off; inspect runner logs before concluding that inference is stalled. |
| Missing GPU metrics | Check `nvidia-smi` or AMD sysfs support and permissions. |
| Web mode won't start | Install the [`web` extra](#requirements-and-installation) in the same environment as `olmon`. |
| GufoMon shows OFFLINE | Check the Gufo service and address: `curl http://127.0.0.1:8080/health`. Override the default with `--host` or `GUFO_HOST`. |
| GufoMon rates are N/A on first samples | Expected: rates are measured from counter deltas, so the first poll establishes baselines and reports unknown, never zero. |

Useful read-only diagnostics:

```bash
systemctl status ollama
journalctl -u ollama -f -o cat
```

## Licence

Author: Clive Bostock. No licence is specified here; the author should select
one before public redistribution.

## Maintenance utilities

To add OlMon and GufoMon to your applications menu, run the installed
`launcher-setup add` command, or `python3 utils/launcher-setup.py add` from
the `infer-insights` directory in a source checkout. Select
**Infer-Insights Menu Configuration** to manage individual entries. Use
`status` to detect stale commands, `add` to repair them and `remove` to
uninstall the entries. See the
[menu launcher guide](utils/README.md#application-menu-launchers) for individual
dashboards, environment detection and platform requirements.

See [utils/README.md](utils/README.md) for version-synchronised builds, explicit
PyPI/TestPyPI publishing, wheel smoke tests and cross-platform dashboard URL
shortcuts. The `launcher-setup` menu utility ships in the wheel; the dashboard
shortcut and release utilities still run from the source checkout. On Omarchy,
the Linux shortcut can be installed in the user applications directory for
discovery in the Apps menu; the utility guide includes create, update and
delete commands. For example, from the `infer-insights` source directory on Omarchy:

```bash
launcher_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$launcher_dir"
./utils/launcher.sh create linux "$launcher_dir" http://localhost:8765
```

Use a reachable dashboard URL in place of localhost when OLMON runs on a
different host. The shortcut opens an already running server; it does not
start OLMON. See the utility guide for update and delete commands and for
Windows and macOS shortcuts.

To start the local server and open its dashboard after it is ready, use
`olmon --web --open-browser`. Browser opening is opt-in and requires `--web`.
Wildcard bindings open a loopback address; failure to open a browser reports
the URL while the server continues. For a desktop launcher that starts the
local user service and opens the dashboard, see
[Run OLMON as a systemd user service](#run-olmon-as-a-systemd-user-service).
