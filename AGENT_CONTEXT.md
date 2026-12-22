# Multi-tool Workspace Context

This target-owned context records the confirmed layout of this independently
maintained tools repository. Do not record credentials, tokens, connection
values, wallets, or other secret material.

## Table of Contents

- [Managed Tool Catalogue](#managed-tool-catalogue)
- [Workspace Placement Mappings](#workspace-placement-mappings)
- [Shared Development Conventions](#shared-development-conventions)
- [Cross-tool Relationships](#cross-tool-relationships)
- [Configuration and Secret Boundaries](#configuration-and-secret-boundaries)
- [Release and Generated Artefacts](#release-and-generated-artefacts)

## Managed Tool Catalogue

| Tool | Purpose | Primary runtime | Maintainer entry point | Confidence |
| --- | --- | --- | --- | --- |
| `bdds` | Selenium/Behave APEX test automation framework | Python, Bash, PowerShell | `bin/`, `src/controller/`, `features/` | confirmed |
| `bdds_pw` | Playwright-oriented BDDS test automation framework | Python, Bash, PowerShell | `bin/`, `src/controller/`, `features/` | confirmed |
| `DGConfluence` | Confluence client, CLI, and MCP server | Python/Poetry | `src/dg_confluence/` | confirmed |
| `DGJira` | Jira client, CLI, and MCP server | Python/Poetry | `src/dg_jira/` | confirmed |
| `git` | Repository Git hook material | Bash | `hooks/prepare-commit-msg` | confirmed |
| `tunnel-dg` | OCI bastion SSH tunnelling utility | Bash | `tunnel-dg.sh` | confirmed |
| `tunnel-ztb` | Zero Trust Bastion SSH tunnelling utility | Bash | `tunnel-ztb.sh` | confirmed |

## Workspace Placement Mappings

| Component role | Expected placement | Evidence |
| --- | --- | --- |
| Managed tool roots | `bdds/`, `bdds_pw/`, `DGConfluence/`, `DGJira/`, `git/`, `tunnel-dg/`, `tunnel-ztb/` | Root README repository map and template topology |
| Tool source and runtime ownership | Inside its own managed tool directory | Each selected tool has independent manifests, entry points, or scripts |
| Unmanaged tools | Other top-level directories | Template topology deliberately selects only the listed tools |
| Shared source library | none confirmed | No shared source package is confirmed for these managed tools |

## Shared Development Conventions

| Concern | Repository rule |
| --- | --- |
| Python packaging | Each Python tool owns its own `pyproject.toml` and lock/dependency files |
| Shell tooling | Tool-local launchers and `utils/` scripts retain their existing platform conventions |
| Documentation | Use British English |
| Validation | Run the relevant tool-local command; no repository-wide validation command is confirmed |

## Cross-tool Relationships

| Source tool | Related tool | Relationship | Confidence |
| --- | --- | --- | --- |
| `bdds` | `bdds_pw` | Parallel implementations sharing a similar framework layout | confirmed |
| Any other pair | none confirmed | No implementation dependency established from repository evidence | confirmed |

## Configuration and Secret Boundaries

| Tool group | Configuration locations or variable labels | Secret boundary |
| --- | --- | --- |
| BDD tools | `resources/config/`, `resources/parameters/`, `config_samples/` | Credentials remain outside the repository or in local configuration |
| MCP clients | Environment files and `DG_*_ENV_FILE`/`DG_*_CONFIG_FILE` labels | PATs and environment-file values are never committed |
| Tunnel tools | `resources/*.csv`, environment-variable labels, OCI/OSSH configuration | Connection and authentication material remains external or approved configuration data |

## Release and Generated Artefacts

| Tool group | Release mechanism | Generated artefact rule |
| --- | --- | --- |
| Python clients | Tool-local `utils/package.sh` | `dist/` is generated and not committed unless explicitly required |
| BDD tools | Tool-local build/package utilities | Screenshots and test evidence require task-specific source-control confirmation |
| Tunnel tools | Tool-local `utils/package.sh` and packaging documentation | No generated-artifact rule beyond documented packaging is confirmed |
