# GufoMon handoff report

*From the workshops of Avalon's Software Emporium.*

Date: 2026-12-27 · Package: `infer-insights` 0.4.0 · Branch: `develop`

GufoMon adds a strictly read-only monitor for the Gufo inference server to
the `infer-insights` distribution, alongside the existing OlMon monitor.
This report maps the delivered work to the original request, records the
verification evidence, and lists the assumptions, trade-offs and pending
approvals a reviewer needs.

## Purpose and scope

Extend `infer-insights` so that the Gufo inference engine is monitored with
feature parity to OlMon wherever Gufo's telemetry is reliable, without
touching OlMon's identity or entry points and without ever altering the
monitored service. The design survey is
[gufomon-discovery.md](gufomon-discovery.md); the agreed design is
[gufomon-plan.md](gufomon-plan.md); the telemetry reference is
[gufomon-telemetry.md](gufomon-telemetry.md).

## Deliverables

| Deliverable | Status | Location |
| --- | --- | --- |
| Discovery report | Done (earlier session) | `docs/gufomon-discovery.md` |
| Implementation plan | Done (earlier session) | `docs/gufomon-plan.md` |
| Implementation | Done | See module table below |
| Automated tests and results | Done — 244 passed, 1 skipped; JS 18/18 | `tests/test_gufo_*.py`, `tests/test_prometheus.py`, `tests/test_web_identity.py` |
| Documentation | Done | README GufoMon sections, `docs/gufomon-telemetry.md`, `docs/architecture.md` |
| Development wheel | Done — clean-venv verified, entry points smoke-tested | `dist/releases/0.4.0/infer_insights-0.4.0-py3-none-any.whl` |
| Live read-only integration | Done — verified against the running Gufo service on this host | Results below |
| Handoff report | This document | `docs/gufomon-handoff.md` |

## What was built

New modules:

- `src/olmon/identity.py` — `AppIdentity` display objects
  (`OLMON_IDENTITY`, `GUFOMON_IDENTITY`); presentation never branches on
  engine type.
- `src/olmon/core/prometheus.py` — minimal Prometheus text parser
  (colon names, labels, histogram aggregates; malformed lines degrade to
  "metric absent").
- `src/olmon/core/gufo_api.py` — read-only Gufo HTTP access
  (`/health`, `/v1/models`, `/metrics`); GET-only by construction.
- `src/olmon/core/gufo_telemetry.py` — `GufoTelemetryEngine`: counter-delta
  rates, restart discard, honest quality classification, context labelling,
  statistics rows, aggregate workload row.
- `src/olmon/gufo_cli.py` — the single `gufomon` command with extended
  help: the terminal dashboard runs by default and `--web` launches the
  browser dashboard, mirroring `olmon`. Address resolution `--host` →
  `GUFO_HOST` → `http://127.0.0.1:8080`; default web port 8766. (Revision
  2026-12-27: the originally planned separate `gufomon-tui` command was
  consolidated into this command at the user's request.)

Changes to existing modules (all backwards compatible, OlMon defaults
preserve previous behaviour):

- `Snapshot.stats` optional statistics rows (`core/models.py`).
- Engine/identity injection seams: `TelemetryService`, `create_app`,
  `serve`, `build_router`, `render`, `Dashboard.header`, `cli.run_terminal`.
- New `GET /api/v1/identity` route; web dashboard fetches it and applies
  brand, legend, labels and export prefix with OlMon fallbacks; new Server
  statistics panel; STATISTICS section in the terminal renderer.
- `pyproject.toml`: the `gufomon` script, extended
  description/keywords, version 0.4.0 (bumped via `utils/bump_minor.sh`,
  `__init__.py` synchronised).
- `utils/release_tools.py`: the clean-venv wheel smoke test now also
  verifies the GufoMon modules import and both entry points run.
- One bug found and fixed during testing: `_parse` in `gufo_cli.py`
  originally assumed web-only arguments, which crashed terminal mode; the
  consolidated parser removed the split, and validation now follows
  OlMon's rules (`--open-browser` requires `--web`; port checked only in
  web mode).

## Requirement mapping

1. **Discovery** — delivered earlier; the engine implements exactly the
   verified metric surface.
2. **Shared-infrastructure adapter architecture** — one package, one core,
   identity + engine injection; extensible to further engines by adding an
   engine module plus an identity constant.
3. **GufoMon identity, OlMon untouched** — OlMon strings are reproduced in
   `OLMON_IDENTITY` and remain the defaults everywhere; the `olmon` entry
   point and its tests are unchanged.
4. **Feature parity where telemetry exists** — availability, model identity,
   context capacity/occupancy, generation/prefill rates, current/average/
   peak throughput, GPU/system resources, charts, compact/side-by-side
   modes, JSON/CSV export, speculative-decoding, queue and session
   statistics. Configurable address, multiple instances supported.
5. **Telemetry integrity** — missing is never zero; measured/calculated/
   estimated/stale/unavailable stay distinct; context never fabricated or
   carried forward and labelled "excludes retained cache"; LOCF provenance
   kept; no mutating call exists in the codebase path.
6. **Tests** — parser, malformed telemetry, disconnect/reconnect (failed
   polls carry then expire), model handling, calculations, export
   serialisation, entry points, wheel packaging and OlMon regression all
   covered; live read-only integration run against the service on this host
   without restarting or reconfiguring it.
7. **Documentation and packaging** — README, telemetry reference,
   architecture notes; Avalon Software Emporium branding retained; wheel
   verified in a clean venv.
8. **Deliverables** — all listed above.

## Verification evidence

- `python -m pytest`: **244 passed, 1 skipped** (includes the pre-existing
  OlMon regression suite, unchanged and passing).
- `node --test tests/test_dashboard.cjs`: **18 passed, 0 failed**.
- `utils/package.sh 0.4.0`: built sdist + wheel into `dist/releases/0.4.0`.
- `utils/test_wheel_install.sh 0.4.0 <wheel>`: clean venv install, version
  and import checks, `olmon` and `gufomon` `--help` smoke
  tests all pass; web extras confirmed absent (terminal-only venv).
- Live integration against the Gufo service at `http://127.0.0.1:8080`
  (read-only GETs only):
  - Engine: online, `Idle`, served model `qwen` (context 1,048,576),
    17 statistics rows including spec-decode acceptance 60.1%,
    prompt-lookup acceptance 70.6%, prefix-cache hit rate 96.1%.
  - Web (TestClient): `/api/v1/identity` returns the GufoMon identity;
    telemetry/history/stream payloads carry `stats`; first sample
    generation `unknown`, subsequent idle samples confirmed `zero`;
    dashboard page served with the identity-aware asset version.
  - `gufomon -i 1 -n 2` rendered two live samples including the
    STATISTICS section and footer.
  - The Gufo service was not restarted, reconfigured or sent any mutating
    request.

## Testing the development build

All procedures below are read-only with respect to the monitored service:
the manual checks issue only GET requests against Gufo and never restart,
reconfigure or unload it. Steps 1 and 2 need no live service; step 3 runs
on a machine that can reach the Gufo instance (default
`http://127.0.0.1:8080`, overridable with `--host` or `GUFO_HOST`).

### 1. Automated suite (source checkout)

The suite needs no live Gufo service, GPU or journal access; the Gufo tests
run against a stubbed HTTP surface.

```bash
cd infer-insights
python3 -m venv .venv && .venv/bin/python -m pip install -e '.[web,dev]'
.venv/bin/python -m pytest            # expect 246 passed, 1 skipped
node --test tests/test_dashboard.cjs  # expect 18 passed, 0 failed (needs node)
```

Quote the requirement (single quotes shown) so the shell passes
`.[web,dev]` to pip intact; a stray character appended to it — for
example `.[web,dev]~` — makes pip reject it as an invalid editable
requirement.

The GufoMon-specific modules are `tests/test_prometheus.py`,
`tests/test_gufo_api.py`, `tests/test_gufo_telemetry.py`,
`tests/test_gufo_cli.py`, `tests/test_web_identity.py` and
`tests/test_gufo_terminal.py`; run any of them directly with
`.venv/bin/python -m pytest tests/test_gufo_cli.py`.

### 2. Clean-venv wheel verification

Verifies the built wheel installs without dependencies and that every
console script starts:

```bash
PYTHON=.venv/bin/python ./utils/package.sh 0.4.0
PYTHON=.venv/bin/python ./utils/test_wheel_install.sh 0.4.0 \
    dist/releases/0.4.0/infer_insights-0.4.0-py3-none-any.whl
```

Expect exit status 0. The test creates a disposable venv, installs the
wheel with `--no-index --no-deps`, checks the version, confirms the web
extras are absent, and runs `olmon --help`, `gufomon --help` and the
GufoMon module import. Note: if `python -m build` fails with
"'build' is a package and cannot be directly executed", install the
`build` module into the venv first (the repo-root `build/` directory
otherwise shadows it).

### 3. Manual checks against a running Gufo instance

With GufoMon installed (`pip install "dist/releases/0.4.0/infer_insights-0.4.0-py3-none-any.whl[web]"`):

```bash
# Terminal dashboard: two live samples against the default instance
gufomon -i 1 -n 2
# Expect: ONLINE, served model with configured capacity, an aggregate
# workload row, a STATISTICS section, and N/A (not zero) for anything
# Gufo does not report.

# Web dashboard: check identity, telemetry and the dashboard page
gufomon --web --port 8799 &
curl -s http://127.0.0.1:8799/api/v1/identity      # expect "name": "GufoMon"
curl -s http://127.0.0.1:8799/api/v1/telemetry     # expect host.online true, stats list
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8799/   # expect 200
kill %1
```

Additional checks worth making:

- **Multiple instances:** `gufomon --host <other-instance>:8080` monitors a
  second Gufo without affecting the first.
- **Validation:** `gufomon --open-browser` (without `--web`) must fail with
  exit status 2; `gufomon --port 0 --web` must fail.
- **Integrity spot-checks:** stop nothing — simply watch an idle server and
  confirm the first sample after start shows unknown generation (not zero),
  and that a server restart (if one happens independently) produces an
  unknown cycle rather than a negative rate.
- **OlMon regression:** `olmon --help` and the pytest suite must be
  unaffected by any GufoMon change.

## Assumptions

- Gufo's `kv_cache_usage_ratio` is the only context-occupancy signal and
  excludes retained cache; every view labels it as understating residency.
- `llamacpp:predicted_tokens_seconds` / `prompt_tokens_seconds` gauges are
  stale between requests and are confined to the statistics panel.
- Gufo exposes no per-request identity, so the workload row is explicitly
  an aggregate.
- The Gufo version is not available over HTTP and stays `Unknown`.
- Journal-based Gufo telemetry is out of scope (no verified journal schema).

## Trade-offs

- **Counter deltas instead of server gauges** for rates: honest and
  windowed, but a rate is unavailable on the first poll and after a
  detected restart (reported unknown, never negative or fabricated).
- **Context never carried forward**: gaps appear where OlMon would hold a
  value, by design, because a stale KV ratio is not an estimate of current
  occupancy.
- **One aggregate workload row**: simpler and honest, but per-request
  concurrency detail is unavailable until Gufo exposes it.
- **Histogram means are cumulative since server start**; windowing them
  would require retaining raw buckets, which was rejected for memory and
  complexity.
- **Web port 8766 default** for GufoMon so both monitors can run side by
  side without configuration.

## Reviewer checkpoints

1. `src/olmon/core/gufo_telemetry.py` — the integrity rules (restart
   discard, carry limits, context handling, stats omission) are the core
   contract; `tests/test_gufo_telemetry.py` mirrors them one-to-one.
2. The injection seams default to OlMon everywhere; confirm no default
   path changed by inspecting `web/server.py`, `web/service.py`,
   `web/routes.py`, `terminal/renderer.py` diffs.
3. `gufo_cli._parse` — follows OlMon's `validate_config` rules:
   `--open-browser` requires `--web`, the port range is checked only in
   web mode, and the host regex always applies.
4. `utils/release_tools.py` — the added GufoMon smoke-test lines only
   extend the existing clean-venv check.
5. Front-end `dashboard.js` — identity fetch is optional and sandbox-safe
   (`typeof fetch` guard; OlMon fallbacks keep existing JS tests green).

## Pending approvals (not done)

- PyPI publication.
- Merge to `main`.
- Any change to the Gufo service, journal-based telemetry, or a new
  PyPI distribution.

Guardrails applied: development-core, test-design, change-impact,
plain-speaking-communication, generated-code-review, python-standards,
software-branding.