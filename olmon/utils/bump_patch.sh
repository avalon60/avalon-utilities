#!/usr/bin/env bash
# Author: Clive Bostock
# Date: 22-Dec-2026
# Description: Run the OLMON bump patch utility.
# Purpose: Provide a portable wrapper for the shared Python utility.
# Usage: ./utils/bump_patch.sh --help
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
set -euo pipefail
utility_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ -n "${PYTHON:-}" ]]; then
    interpreter="$PYTHON"
elif command -v python3 >/dev/null 2>&1; then
    interpreter=python3
else
    interpreter=python
fi
exec "$interpreter" "$utility_dir/release_tools.py" bump patch "$@"
