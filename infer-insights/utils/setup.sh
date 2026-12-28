#!/usr/bin/env bash
# Author: Clive Bostock
# Date: 28-Dec-2026
# Description: Install infer-insights and its web dependencies in a user virtual environment.
# Purpose: Create or upgrade the infer-insights application environment.
# Usage: ./utils/setup.sh [-f] /path/to/infer_insights-0.5.1-py3-none-any.whl
set -euo pipefail

usage() {
    printf 'Usage: %s [-f] <wheel-path>\n' "${0##*/}"
    printf 'Install or upgrade infer-insights in ~/Apps/infer-insights-env.\n'
    printf '  -f  Force reinstallation, including when the version is unchanged.\n'
    printf '  -h  Show this help.\n'
}

force=false
while getopts ':fh' option; do
    case "$option" in
        f) force=true ;;
        h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
shift "$((OPTIND - 1))"

if [[ $# -ne 1 ]]; then
    usage >&2
    exit 2
fi
wheel=$1
if [[ ! -f "$wheel" || "${wheel##*/}" != infer_insights-*.whl ]]; then
    printf 'Expected an existing infer-insights wheel: %s\n' "$wheel" >&2
    exit 2
fi

env_dir="$HOME/Apps/infer-insights-env"
if [[ -e "$env_dir" && ! -f "$env_dir/pyvenv.cfg" ]]; then
    printf 'Target exists but is not a Python virtual environment: %s\n' "$env_dir" >&2
    exit 1
fi
if [[ ! -e "$env_dir" ]]; then
    mkdir -p -- "$HOME/Apps"
    python3 -m venv "$env_dir"
fi

install_options=(install --upgrade)
if "$force"; then
    install_options+=(--force-reinstall)
fi
"$env_dir/bin/python" -m pip "${install_options[@]}" "${wheel}[web]"
printf 'Installed infer-insights in %s\n' "$env_dir"
