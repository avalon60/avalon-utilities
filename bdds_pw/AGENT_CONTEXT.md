# BDDS Playwright Context

This target-owned context records the confirmed placement of the
Playwright-oriented BDDS framework. Keep credentials and environment-specific
connection values outside this file.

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
| Purpose | Playwright-oriented Behave automation for Oracle APEX applications |
| Runtime | Python with Playwright, Behave, Bash/Git Bash, and PowerShell launchers |
| Relationship to `bdds` | Parallel framework with a similar top-level layout; do not copy implementation assumptions between them |

## Entrypoints

| Entrypoint | Kind | Placement | Evidence |
| --- | --- | --- | --- |
| Behave lifecycle | Test runner support | `features/environment.py` | Root README |
| Framework orchestration | Python controller | `src/controller/bdds_orc.py` | Tool source |
| Playwright APEX wrappers | Python library | `src/lib/papex.py` | Root README |
| Command wrappers | Bash/PowerShell commands | `bin/` | Tool layout |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Framework controllers | `src/controller/` | confirmed |
| Reusable framework libraries | `src/lib/` | confirmed |
| Playwright-specific helpers | `src/lib/pw/` when present | confirmed |
| Executable behaviour specifications | `features/*.feature` | confirmed |
| Step definitions and hooks | `features/steps/`, `features/environment.py` | confirmed |
| Test data-management assets | `features/data_mgmt/` | confirmed |
| Application-specific assets | `apps/<application>/` | confirmed |
| APEX exports | `apex/` | confirmed |
| JavaScript browser helpers | `js/` | confirmed |
| Runtime configuration and parameters | `resources/config/`, `resources/parameters/` | confirmed; setup completeness requires local verification |
| Configuration samples | `config_samples/resources/` | confirmed |
| Templates | `resources/templates/` | confirmed |
| Screenshots or evidence | `screenshots/` | confirmed placement; source-control rule unconfirmed |

## Configuration and External Effects

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Framework configuration | `resources/config/` | Existing tree may require local setup; do not invent missing defaults |
| Browser, database, and identity access | Lifecycle and library configuration | Treat as external, credential-backed operations |
| Browser automation | Playwright helpers and feature steps | Preserve test-data and target-environment boundaries |

## Validation and Release

| Activity | Repository-supported procedure | Confidence |
| --- | --- | --- |
| Focused behaviour run | Use the relevant wrapper in `bin/` with existing local configuration | confirmed wrapper placement; exact invocation depends on configured project |
| Framework build/package | Use the existing relevant script in `utils/` | confirmed |
| Release authority | none confirmed | confirmed absence of repository evidence |

## Generated Artefacts

| Artefact | Placement | Rule |
| --- | --- | --- |
| Screenshots and test evidence | `screenshots/` | Retention and source-control status require task-specific confirmation |
