# Repository Context

This repository maintains infer-insights, a collection of read-only Linux
monitors for Ollama and Gufo with terminal and browser dashboards. The
monitors share a telemetry core.

## Managed Tool Catalogue

| Tool | Directory | Purpose | Runtime | Entry point | Validation |
| --- | --- | --- | --- | --- | --- |
| infer-insights | `infer-insights/` | Monitor Ollama and Gufo in a terminal or browser | Python on Linux | `infer-insights/src/olmon/cli.py` and `infer-insights/src/olmon/gufo_cli.py` | `python -m pytest` and `node --test tests/test_dashboard.cjs` |

## Repository layout

| Path | Purpose |
| --- | --- |
| `infer-insights/pyproject.toml` | Python package metadata, dependencies and the `olmon` console entry point. |
| `infer-insights/src/olmon/` | The installable package, including the shared telemetry core and terminal and web dashboards. |
| `infer-insights/src/olmon/web/static/` | Bundled browser assets, including ECharts. |
| `infer-insights/tests/` | Python and browser dashboard regression tests. |
| `infer-insights/utils/` | Packaging, version, release and launcher utilities. |
| `infer-insights/docs/` | OLMON architecture and web dashboard documentation. |
| `docs/` | Repository guardrails and specifications. |

Start with the [infer-insights README](infer-insights/README.md) for installation, CLI usage and
systemd setup. Run `python -m pytest` and
`node --test tests/test_dashboard.cjs` from `infer-insights/` when those checks apply.
Use British English in comments and documentation.

## Runtime configuration

OLMON reads the Ollama API and follows the local Ollama journal when journal
access is available. The web dashboard has optional dependencies and binds to
loopback by default. Keep credentials and private runtime configuration
outside source control and this context file.

## Release and generated artefacts

Use the [release utilities](infer-insights/utils/README.md) to keep the package version
in `pyproject.toml` and `src/olmon/__init__.py` in sync. From `infer-insights/`,
`./utils/package.sh VERSION` builds the wheel, source distribution and
release manifest under `dist/releases/VERSION/`. Use
`./utils/test_wheel_install.sh VERSION WHEEL_PATH` to smoke-test the wheel.
Keep build output and release artefacts out of version control unless
explicitly requested.
