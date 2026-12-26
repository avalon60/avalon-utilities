# Repository Context

OLMON is the sole maintained tool in this repository. It is a read-only Linux
monitor for Ollama with terminal and browser dashboards. Both dashboards use
the same telemetry core.

## Managed Tool Catalogue

| Tool | Directory | Purpose | Runtime | Entry point | Validation |
| --- | --- | --- | --- | --- | --- |
| OlMon | `olmon/` | Monitor Ollama in a terminal or browser | Python on Linux | `olmon/src/olmon/cli.py` | `python -m pytest` and `node --test tests/test_dashboard.cjs` |

## Repository layout

| Path | Purpose |
| --- | --- |
| `olmon/pyproject.toml` | Python package metadata, dependencies and the `olmon` console entry point. |
| `olmon/src/olmon/` | The installable package, including the shared telemetry core and terminal and web dashboards. |
| `olmon/src/olmon/web/static/` | Bundled browser assets, including ECharts. |
| `olmon/olmon.py` | Independent standalone terminal monitor. The wheel uses the package under `src/olmon/`. |
| `olmon/tests/` | Python and browser dashboard regression tests. |
| `olmon/utils/` | Packaging, version, release and launcher utilities. |
| `olmon/docs/` | OLMON architecture and web dashboard documentation. |
| `docs/` | Repository guardrails and specifications. |

Start with the [OLMON README](olmon/README.md) for installation, CLI usage and
systemd setup. Run `python -m pytest` and
`node --test tests/test_dashboard.cjs` from `olmon/` when those checks apply.
Use British English in comments and documentation.

## Runtime configuration

OLMON reads the Ollama API and follows the local Ollama journal when journal
access is available. The web dashboard has optional dependencies and binds to
loopback by default. Keep credentials and private runtime configuration
outside source control and this context file.

## Release and generated artefacts

Use the [release utilities](olmon/utils/README.md) to keep the package version
in `pyproject.toml` and `src/olmon/__init__.py` in sync. From `olmon/`,
`./utils/package.sh VERSION` builds the wheel, source distribution and
release manifest under `dist/releases/VERSION/`. Use
`./utils/test_wheel_install.sh VERSION WHEEL_PATH` to smoke-test the wheel.
Keep build output and release artefacts out of version control unless
explicitly requested.
