# GufoMon - Telemetry Accuracy and Memory Accounting

Date: 2026-12-27
Package: infer-insights (GufoMon), developed on branch `develop`
Scope: GPU memory accounting on AMD Strix Halo, context capacity vs harness
limit, generation throughput semantics, Gufo version discovery, and
preservation of architectural constraints.

All findings below are backed by evidence captured from the live system:
AMDGPU sysfs counters, a full Prometheus scrape of the running Gufo service
(`/tmp/gufomon-accuracy/metrics.txt`), the Gufo HTTP surface (`/health`,
`/v1/models`, `/metrics`), and the service unit configuration.

---

## 1. GPU memory accounting on AMD Strix Halo

### Finding: defect confirmed and corrected

`ResourceCollector.amd()` in `src/olmon/core/resources.py` read only
`mem_info_vram_used` / `mem_info_vram_total`. On Strix Halo (gfx1151) these
describe the small *dedicated* VRAM reservation, not the memory the GPU
actually uses.

Live sysfs evidence (card1/device):

| Counter | Bytes | Human |
| --- | --- | --- |
| mem_info_vram_total | 536,870,912 | 512.0 MiB |
| mem_info_vram_used | 472,821,760 | 451.0 MiB |
| mem_info_gtt_total | 129,840,971,776 | 120.9 GiB |
| mem_info_gtt_used | 60,882,083,840 | 56.7 GiB |

The dedicated VRAM reservation is 512 MiB, while ~56.7 GiB of GTT (system
memory mapped for GPU access) is in use. Reporting VRAM alone understated
GPU memory use by more than two orders of magnitude and made the "GPU
memory" meter read 89% of a 512 MiB pool that has nothing to do with the
model's actual footprint.

### Correction

`amd()` now reads `mem_info_gtt_used` / `mem_info_gtt_total` as well, and
the VRAM reading is relabelled so the two pools are never confused:

* `GPU VRAM` - dedicated VRAM reservation (as before, relabelled).
* `GPU GTT (system)` - system memory mapped for GPU access. Emitted only
  when the kernel exposes GTT counters, so GPUs without them are unaffected.

The existing `shared_ram_warning` ("AMD memory may share RAM; do not add
totals") already covers the UMA overlap and is unchanged.

### Before / after (live smoke test against the running Gufo service)

Before:

```
GPU memory         #############################---   89.3%  457.0 MiB / 512.0 MiB
```

After:

```
GPU VRAM         #############################---   89.3%  457.0 MiB / 512.0 MiB
GPU GTT (system) ###############-----------------   46.9%  56.7 GiB / 120.9 GiB
```

The web dashboard renders the same readings as meter bars (label-agnostic,
so no JS change was needed for this section).

---

## 2. Context capacity vs harness limit

### Finding: not a GufoMon defect; labelling improved

Three different "context" numbers exist in this deployment:

1. **Model native / server-configured context length: 1,048,576.**
   `/v1/models` reports `context_length: 1048576` for `qwen4-35b-a3b-q4`.
   The Gufo service unit (`/etc/systemd/system/gufo.service`) runs
   `gufo serve` with no `--context` flag, so the effective server-side
   context is the model native length.
2. **Client harness limit: 200,000.** `~/.config/gufo/context-overrides.json`
   contains `{"qwen4-35b-a3b-q4": 200000}`, but this file is not applied to
   the running service (no `--context` flag, and the overrides file is not
   referenced by the unit). Any 200K ceiling is enforced client-side by the
   harness, which is invisible to Gufo's read-only HTTP surface.
3. **GufoMon's display:** it shows the server-reported value (1), which is
   the only context length the monitored API actually exposes. KV-cache
   occupancy (`llamacpp:kv_cache_usage_ratio`) is computed against that
   capacity and scaled by session count, exactly as the server defines it.

GufoMon cannot observe client harness limits, and it should not: the engine
is read-only and reports what the server reports. The confusion was a
labelling gap, so the basis is now stated explicitly.

### Correction

`GUFOMON_IDENTITY` gained a `context_basis` note, rendered under the model
section in the terminal and under the models heading in the web dashboard:

```
Server-configured context length; client harness limits are not visible to
this monitor.
```

OlMon's identity carries an empty note, so its rendering is unchanged.

If the 200K limit is wanted server-side, the fix belongs in the Gufo
service configuration (pass `--context 200000` or make the service consume
`context-overrides.json`), not in GufoMon. That change was deliberately not
made here: it alters the monitored service, which is outside this task's
read-only scope.

### Update (2026-12-28): runtime capacity is now read from /props

The survey above missed Gufo's documented status routes `GET /props` and
`GET /slots`, which report the running server's effective per-session
context (`default_generation_settings.n_ctx`) and session count
(`total_slots`) directly. Live probes of both on this host confirm the
section's conclusion: the running service was started without `--context`,
so the effective runtime capacity is 1,048,576 per session, equal to the
advertised value, and the 200K overrides file is still not applied.

GufoMon has since been extended (effective-context-capacity work, see
[gufomon-telemetry.md](gufomon-telemetry.md)) to poll `/props` every cycle
and keep the two capacities distinct: token estimates and the workload
denominator use the runtime capacity, the utilisation percentage comes
from the server's own ratio, and an unavailable runtime capacity is
reported as unknown rather than silently substituted by the advertised
value.

---

## 3. Generation throughput semantics

### Finding: measurements were correct; one label was misleading

The engine derives rates from cumulative counter deltas
(`llamacpp:tokens_predicted_total` and friends) and never trusts the
server's between-request rate gauges. Evidence from the live scrape:

| Source | Value at capture time | Meaning |
| --- | --- | --- |
| `tokens_predicted_total` (counter) | 333,984 | Cumulative output tokens since server start |
| `predicted_tokens_seconds` (gauge) | 105.03 t/s | Server-reported; only updates between requests, stale while idle |
| `spec_decode_num_draft_tokens_total` | 352,162 | Draft tokens proposed (speculative decoding) |
| `spec_decode_num_accepted_tokens_total` | 212,945 | Draft tokens accepted |

The five displayed rate figures now have unambiguous meanings:

* **CURRENT** - rate measured from the counter delta over this poll
  interval (the freshest windowed measurement).
* **60s OBSERVED** - rate across the retained ~60-second window
  (`_rolling_rate`).
* **LIFETIME AVG** (was labelled "REQUEST AVG") - `tokens / decode_seconds`
  from cumulative counters, i.e. the average since server start. Gufo
  exposes no per-request identity, so a per-request average does not exist;
  the old label implied one.
* **PEAK** - the largest per-interval measured rate since the monitor
  started (or the last R reset). It is a GufoMon observation, not a server
  figure. The 148 t/s peak quoted by the client harness was measured by the
  harness itself; GufoMon's peak covers only its own polling window since
  launch and will differ until both observe the same burst.
* **Reported generation** (statistics row) - the server's
  `predicted_tokens_seconds` gauge, labelled "server-reported; updates
  between requests", kept only as a clearly-marked reference.

### Speculative decoding: no double-counting

Throughput rates are computed solely from `tokens_predicted_total`, which
counts output tokens (accepted speculative tokens are output tokens;
rejected drafts never enter it). Draft and accepted counters are separate
families used only for the "Spec decode acceptance" and
"Spec acceptance (since reset)" statistics rows. The live numbers confirm
the families are independent: 333,984 total output tokens against 352,162
proposed / 212,945 accepted drafts. No correction was needed.

### Correction

A new `avg_label` / `avg_column` identity pair drives the label in both
presentation layers:

* Terminal: `REQUEST AVG` -> `LIFETIME AVG` (GufoMon only).
* Web table column: "Request average" -> "Lifetime average" (GufoMon only).
* OlMon keeps `REQUEST AVG` / "Request average", where the average truly is
  per-request.

Before / after (GufoMon terminal workload row):

```
Before:  CURRENT  60s OBSERVED  REQUEST AVG  PEAK
After:   CURRENT  60s OBSERVED  LIFETIME AVG PEAK
```

---

## 4. Gufo version discovery

### Finding: no HTTP mechanism exists; version stays "Unknown"

Probed against the live service, all returned 404 or carried no version:

* `/version`, `/v1/version`, `/api/version` - 404.
* `/health` - returns a boolean-style health payload, no version field.
* `/metrics` Prometheus scrape (17,875 bytes) - zero lines matching
  version, build, revision or commit.
* `/v1/models` - model entries carry no server version.

The Gufo installation directory does contain
`manifest.json` with version and revision, but reading a local filesystem
path from a monitor that may run against a remote endpoint would be wrong
and would break the read-only, network-only contract.

### Decision

`HostInfo.version` remains `'Unknown'` for Gufo. This is honest reporting
of an unavailable field, consistent with the engine's rule that missing
telemetry stays unknown rather than guessed. If Gufo adds a version
endpoint or metric in a future release, discovery is a one-line change in
`gufo_telemetry.py`.

---

## 5. Architectural constraints: preserved

* **Read-only engine.** No mutating HTTP calls were added; the engine still
  only polls `/health`, `/v1/models` and `/metrics`.
* **Identity-driven presentation.** The new labels flow through
  `AppIdentity` (`avg_label`, `avg_column`, `context_basis`); neither the
  terminal renderer nor dashboard.js branches on engine type.
* **OlMon unchanged.** `OLMON_IDENTITY` keeps its previous strings; the
  existing byte-identical-default-rendering test
  (`test_olmon_default_rendering_is_unchanged`) still passes, proving OlMon
  output is unaffected.
* **Honest telemetry rules intact.** Counter-delta rates, restart
  re-baselining, never-carried-forward context, omitted-when-absent
  statistics: all existing contract tests pass unmodified.
* **No PyPI publication.** Changes live in the repository only.

---

## 6. Changes made

| File | Change |
| --- | --- |
| `src/olmon/core/resources.py` | `amd()` reads GTT counters; VRAM reading relabelled `GPU VRAM`; new `GPU GTT (system)` reading when the kernel exposes GTT. |
| `src/olmon/identity.py` | New `avg_label`, `avg_column`, `context_basis` fields on `AppIdentity`; values added to both identities. |
| `src/olmon/terminal/renderer.py` | Average-rate label taken from identity; context-basis note rendered under the model block. |
| `src/olmon/web/static/js/dashboard.js` | Web table column heading taken from identity; context-basis note rendered under the models heading. |
| `src/olmon/web/static/css/dashboard.css` | New `.note` style for the basis note. |
| `README.md` | System resources table updated: `GPU VRAM` and `GPU GTT (system)` rows with the UMA explanation. |
| `tests/test_resources.py` | GTT coverage in the AMD stub; new test for kernels without GTT counters. |
| `tests/test_gufo_terminal.py` | New label and context-note assertions for both identities. |

## 7. Test results

* Full regression suite: **248 tests, all passed** (`.venv/bin/python -m
  pytest tests`, exit code 0), run after all changes.
* New tests: `test_amd_omits_gtt_when_kernel_does_not_expose_it`,
  `test_render_olmon_keeps_request_average_label`; extended
  `test_amd_reads_sysfs` (GTT value, kind and detail) and
  `test_render_uses_gufomon_identity` (LIFETIME AVG, harness note).
* Live smoke test against the running Gufo service on 127.0.0.1:8080
  confirmed the terminal renders `GPU VRAM`, `GPU GTT (system)`,
  `LIFETIME AVG` and the context-basis note from real telemetry.

## 8. Remaining limitations

1. **Version stays Unknown.** No version is discoverable over Gufo's HTTP
   surface (Section 4).
2. **Harness limits invisible.** The 200K client-side ceiling cannot be
   shown; the note explains the basis but GufoMon cannot display a limit it
   cannot observe.
3. **LIFETIME AVG is server-lifetime, not monitor-lifetime.** It spans the
   whole Gufo uptime (reset only when Gufo restarts), so it converges
   slowly after heavy short bursts.
4. **PEAK scope.** GufoMon's peak covers only polling intervals since the
   monitor started or was reset; it will not match client-harness-quoted
   peaks exactly.
5. **GTT percentage semantics.** `GPU GTT (system)` percentage is GTT use
   over the GTT pool (roughly half of system RAM on this host), not over
   total physical RAM; the shared-RAM warning already cautions against
   adding the pools together.
6. **Deployed wheel not refreshed.** The running `gufo-mon` service still
   serves 0.4.0 from `~/Apps/olmon-venv`; redeploying the rebuilt wheel is
   a separate step (no PyPI publication per the task constraints).