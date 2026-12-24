# DGConfluence Context

This target-owned context records the confirmed placement of the Confluence
client, CLI, and MCP server. Do not record PAT values or environment-file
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
| Purpose | Python Confluence client, read-page CLI, and access-controlled MCP server |
| Runtime | Python 3.11+ managed with Poetry |
| Default MCP posture | Read-only; write access requires explicit non-secret configuration |

## Entrypoints

| Entrypoint | Kind | Placement or command | Evidence |
| --- | --- | --- | --- |
| Client library | Python package | `src/dg_confluence/client.py` | Tool README |
| Read-page CLI | Console script | `dg-confluence-read-page` | `pyproject.toml` |
| MCP server | Console script | `dg-confluence-mcp` | `pyproject.toml` |
| Tests | Pytest suite | `tests/` | Tool README |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Importable package and adapters | `src/dg_confluence/` | confirmed |
| CLI command implementation | `src/dg_confluence/cli_read_page.py` | confirmed |
| MCP adapter | `src/dg_confluence/mcp_server.py` | confirmed |
| Tests and fixtures | `tests/`, `tests/fixtures/` | confirmed |
| Build, version, and dependency metadata | `pyproject.toml`, `poetry.lock` | confirmed |
| Packaging utilities | `utils/` | confirmed |
| Distribution output | `dist/` | confirmed; generated and normally untracked |
| Imported skills pack | `codex-all-skills-pack-*/` | present; ownership and maintenance role require explicit task confirmation |

## Configuration and Authority

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Runtime credentials | `DG_CONFLUENCE_ENV_FILE`, `CONFLUENCE_URL`, `CONFLUENCE_PERSONAL_TOKEN` | Environment file or process environment; never commit token values |
| MCP tuning | `DG_CONFLUENCE_CONFIG_FILE`, `dg_confluence.ini` | Non-secret configuration; missing or read-only access mode keeps MCP read-only |
| Page updates | MCP write tool | Requires explicit `access_modes` write configuration and task authority |

## Validation and Release

| Activity | Command or procedure |
| --- | --- |
| Dependency and metadata validation | `poetry check` |
| Tests | `poetry run pytest` |
| CLI smoke check | `poetry run dg-confluence-read-page -h` |
| Package build | `./utils/package.sh -v <version>` |
| Release authority | none confirmed; follow an explicit release request |

## Generated Artefacts

| Artefact | Placement | Rule |
| --- | --- | --- |
| Wheels and source distributions | `dist/` | Generated; do not commit unless explicitly required |
