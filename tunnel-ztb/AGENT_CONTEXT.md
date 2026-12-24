# DG Zero Trust Bastion Tunnel Context

This target-owned context records the confirmed placement of the Zero Trust
Bastion tunnel utility. Do not record connection identifiers, host addresses,
token values, secrets, or local OCI/OSSH configuration values.

## Table of Contents

- [Purpose and Runtime](#purpose-and-runtime)
- [Entrypoints](#entrypoints)
- [Component Placement Mappings](#component-placement-mappings)
- [Configuration and External Effects](#configuration-and-external-effects)
- [Validation and Release](#validation-and-release)
- [Generated Artefacts](#generated-artefacts)

## Purpose and Runtime

| Fact | Value |
| --- | --- |
| Purpose | Zero Trust Bastion SSH tunnelling to Digital Government private resources |
| Runtime | Portable Bash for macOS, Linux, and Git Bash |
| External effect | Authenticates with OCI/OSSH and opens SSH tunnels; may obtain IAM DB tokens |

## Entrypoints

| Entrypoint | Kind | Placement | Evidence |
| --- | --- | --- | --- |
| Main tunnel command | Bash script | `tunnel-ztb.sh` | Tool README |
| Keep-alive support | Bash helper | `resources/keep_alive.sh` | Tool layout |
| Packaging | Shell utility | `utils/package.sh` | Tool layout |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Main user command | `tunnel-ztb.sh` | confirmed |
| Tunnel configuration data | `resources/config.csv` | confirmed |
| Runtime helper and notification assets | `resources/` | confirmed |
| Packaging and maintenance utilities | `utils/` | confirmed |
| Python development metadata | `pyproject.toml`, `poetry.lock` | confirmed |
| Shared source library | none confirmed | confirmed absence of repository evidence |

## Configuration and External Effects

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Connection selection | `resources/config.csv` or `-C <file>` | Treat mapping changes as operationally sensitive; do not change without an authorised request |
| OCI/OSSH profiles and DB-token settings | Environment-variable labels and local OCI configuration | Credentials and profile content remain outside the repository |
| Browser authentication, token retrieval, and tunnels | Main script invocation | Requires explicit authority to run against an environment |

## Validation and Release

| Activity | Command or procedure |
| --- | --- |
| Shell syntax | `bash -n tunnel-ztb.sh` |
| Safe command check | `./tunnel-ztb.sh -h` or `-R` only when authorised OCI access is available |
| Packaging | `./utils/package.sh` |
| Release authority | none confirmed; follow an explicit release request |

## Generated Artefacts

| Artefact | Placement | Rule |
| --- | --- | --- |
| Package output | Determined by the packaging workflow | Source-control rule requires explicit release confirmation |
