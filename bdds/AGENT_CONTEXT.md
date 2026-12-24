# BDDS Context

This target-owned context records the confirmed placement of the Selenium-based
BDDS framework. Keep credentials and environment-specific connection values
outside this file.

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
| Purpose | Selenium and Behave automation for Oracle APEX applications |
| Runtime | Python with Selenium, Behave, Bash/Git Bash, and PowerShell launchers |
| Supported application assets | `apps/` contains application-specific automation assets |

## Entrypoints

| Entrypoint | Kind | Placement | Evidence |
| --- | --- | --- | --- |
| Behave lifecycle | Test runner support | `features/environment.py` | Root README |
| Framework orchestration | Python controller | `src/controller/bdds_orc.py` | Root README |
| Command wrappers | Bash/PowerShell commands | `bin/` | Tool layout |
| Packaging and maintenance | Shell/PowerShell utilities | `utils/` | Tool layout |

## Component Placement Mappings

| Component role | Expected path or pattern | Confidence |
| --- | --- | --- |
| Framework controllers | `src/controller/` | confirmed |
| Reusable framework libraries and Selenium APEX wrappers | `src/lib/` | confirmed |
| Executable behaviour specifications | `features/*.feature` | confirmed |
| Step definitions and hooks | `features/steps/`, `features/environment.py` | confirmed |
| Test data-management assets | `features/data_mgmt/` | confirmed |
| Application-specific page/test assets | `apps/<application>/` | confirmed |
| APEX exports used by automation | `apex/` | confirmed |
| JavaScript browser helpers | `js/` | confirmed |
| Runtime configuration and parameters | `resources/config/`, `resources/parameters/` | confirmed |
| Configuration samples | `config_samples/resources/` | confirmed |
| Templates | `resources/templates/` | confirmed |
| Project-library samples | `project_lib/`, `project_lib/samples/` | confirmed |
| Screenshots or evidence | `screenshots/` | confirmed placement; source-control rule unconfirmed |

## Configuration and External Effects

| Concern | Location or label | Boundary |
| --- | --- | --- |
| Framework configuration | `resources/config/` | Do not store secret values in source-controlled context |
| Parameters | `resources/parameters/` | Preserve existing project-specific parameter conventions |
| Browser, database, and identity access | Behave lifecycle and library configuration | Treat as external, credential-backed operations |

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
