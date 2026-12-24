# DGJira Context

This target-owned context records the confirmed placement of the Jira client,
CLI utilities, and MCP server. Do not record PAT values or environment-file
contents.

## Table of Contents

- [Purpose and Runtime](#purpose-and-runtime)
- [Entrypoints](#entrypoints)
- [Component Placement Mappings](#component-placement-mappings)
- [Configuration and Authority](#configuration-and-authority)
- [Validation and Release](#validation-and-release)
- [Generated Artefacts](#generated-artefacts)

## Purpose and Runtime

| Fact | Value |
| --- | --- |
| Purpose | Python Jira client, CLI utilities, and access-controlled MCP server |
| Runtime | Python 3.11+ managed with Poetry |
| Default MCP posture | Read-only; the only exposed write operation is issue update when configured |

## Entrypoints

| Entrypoint | Kind | Placement or command | Evidence |
| --- | --- | --- | --- |
| Client library | Python package | `src/dg_jira/client.py` | Tool README |
| Read/search/doctor/source-check CLIs | Console scripts | `dg-jira-*` | `pyproject.toml` |
| MCP server | Console script | `dg-jira-mcp` | `pyproject.toml` |
| Tests | Pytest suite | `tests/` | Tool README |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Importable package and adapters | `src/dg_jira/` | confirmed |
| Configuration resolution | `src/dg_jira/config.py` | confirmed |
| CLI implementations | `src/dg_jira/cli_*.py` | confirmed |
| MCP adapter | `src/dg_jira/mcp_server.py` | confirmed |
| Tests and fixtures | `tests/`, `tests/fixtures/` | confirmed |
| Build, version, and dependency metadata | `pyproject.toml`, `poetry.lock` | confirmed |
| Packaging utilities | `utils/` | confirmed |
| Distribution output | `dist/` | confirmed; generated and normally untracked |

## Configuration and Authority

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Runtime credentials | `DG_JIRA_ENV_FILE`, `JIRA_URL`, `JIRA_PERSONAL_TOKEN` labels | Environment file or process environment; never commit token values |
| MCP tuning | `DG_JIRA_CONFIG_FILE`, `dg_jira.ini` | Non-secret configuration; absent access mode remains read-only |
| Issue update | MCP update tool | Requires configured write access and explicit task authority; create, comment, and transition actions are not exposed |

## Validation and Release

| Activity | Command or procedure |
| --- | --- |
| Dependency and metadata validation | `poetry check` |
| Tests | `poetry run pytest` |
| Local diagnostics | `poetry run dg-jira-doctor` |
| Package build | `./utils/package.sh -v <version>` |
| Release authority | none confirmed; follow an explicit release request |

## Generated Artefacts

| Artefact | Placement | Rule |
| --- | --- | --- |
| Wheels and source distributions | `dist/` | Generated; do not commit unless explicitly required |
