# DG Forward SSH Tunnel Context

This target-owned context records the confirmed placement of the OCI bastion
tunnel utility. Do not record connection identifiers, host addresses, secrets,
or local OCI configuration values.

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
| Purpose | OCI bastion-backed SSH forwarding for Digital Government environments |
| Runtime | Portable Bash for macOS, Linux, and Git Bash |
| External effect | Opens and maintains SSH tunnel sessions |

## Entrypoints

| Entrypoint | Kind | Placement | Evidence |
| --- | --- | --- | --- |
| Main tunnel command | Bash script | `tunnel-dg.sh` | Tool README |
| Keep-alive support | Bash helper | `resources/keep_alive.sh` | Tool layout |
| Packaging | Shell utility | `utils/package.sh` | `PACKAGING.md` |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Main user command | `tunnel-dg.sh` | confirmed |
| Connection mapping data | `resources/connections.csv` | confirmed |
| Runtime helper and local notification assets | `resources/` | confirmed |
| Packaging and maintenance utilities | `utils/` | confirmed |
| Version and packaging documentation | `VERSION_CONTROL.md`, `PACKAGING.md` | confirmed |
| Shared source library | none confirmed | confirmed absence of repository evidence |

## Configuration and External Effects

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Connection selection | `resources/connections.csv` or `-C <file>` | Treat mapping changes as operationally sensitive; do not change without an authorised request |
| OCI and SSH authentication | Local OCI CLI, SSH, and YubiKey configuration | Credentials and local configuration remain outside the repository |
| Tunnel creation and cleanup | Main script invocation | Requires explicit authority to run against an environment |

## Validation and Release

| Activity | Command or procedure |
| --- | --- |
| Shell syntax | `bash -n tunnel-dg.sh` |
| Safe command check | `./tunnel-dg.sh -h` or documented listing mode without opening a tunnel |
| Packaging | `./utils/package.sh` following `PACKAGING.md` |
| Release authority | none confirmed; follow an explicit release request |

## Generated Artefacts

| Artefact | Placement | Rule |
| --- | --- | --- |
| Package output | Determined by the packaging workflow | Source-control rule requires explicit release confirmation |
