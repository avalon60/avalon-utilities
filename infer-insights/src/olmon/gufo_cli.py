# Author: clive
# Date: 2026-12-27
# Modified: 2026-12-28 - help text now describes the /props runtime
# capacity source and the advertised-versus-runtime context display.
# Description: Command-line interface for the GufoMon application.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Command-line interface for GufoMon.

``gufomon`` runs the terminal dashboard by default and the web dashboard
with ``--web``, mirroring ``olmon``'s combined command line. Both modes
are strictly read-only: they poll ``/health``, ``/v1/models``, ``/props``
and the Prometheus ``/metrics`` endpoint, and never start, stop,
reconfigure or unload the Gufo service. The address is resolved from
``--host``, then the ``GUFO_HOST`` environment variable, then
``http://127.0.0.1:8080``; run one monitor per Gufo instance to cover
several ports.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys
import textwrap
from typing import Optional, Sequence

from olmon import __version__
from olmon.cli import run_terminal
from olmon.config import TelemetryConfig, WebConfig, count, positive, url_for
from olmon.core.gufo_telemetry import GufoTelemetryEngine
from olmon.identity import GUFOMON_IDENTITY

DEFAULT_HOST = 'http://127.0.0.1:8080'

_EPILOG = textwrap.dedent("""\
    TERMINAL DASHBOARD

    Header
      Hostname, local time, engine label, API address, refresh interval and
      sample number. ONLINE/OFFLINE indicates endpoint reachability. Activity
      is inferred from the requests_processing gauge and counter movement.

    SERVED MODELS
      Gufo's /v1/models list is server configuration, not load state.
      Quantisation, size and keep-alive are not exposed and stay N/A.
      Context shows the advertised capacity (model entry) and the runtime
      capacity the server actually runs with (/props), plus the in-flight
      KV-cache usage reported by the server, which excludes retained cache.
      Utilisation is measured against the runtime capacity; when that is
      unavailable it stays unknown rather than falling back to the
      advertised value.

    INFERENCE
      Poll        Status of the metrics polling cycle.
      CURRENT     Generation rate measured over the latest poll interval.
      LAST RATE   Last measured rate when the latest poll failed.
      60s OBSERVED Generation rate across the retained 60-second window.
      REQUEST AVG  Cumulative generated tokens over cumulative decode time.
      PEAK        Highest measured generation rate since reset.
      REPORTED AVG  Server-reported prompt gauge; updates between requests.

    HISTORY
      One sample per refresh. Green is measured generation, amber measured
      prefill, blue the reported in-flight context ratio. Dim bars are held
      (LOCF) values; "?" marks unknown samples; a missing value is never
      shown as zero. Counter resets from a server restart are discarded,
      not plotted as negative rates.

    STATISTICS
      Speculative-decoding acceptance, prompt-lookup and prefix-cache rates,
      queue gauges, latency histogram means and per-session token totals.
      Histogram means are cumulative since server start.

    WEB MODE
      --web launches the browser dashboard that consumes the same telemetry
      core. It binds to 127.0.0.1:8766 by default so it can run beside
      OlMon; use --bind to listen on another interface (for example a LAN
      address) and --port to change the port. --history-retention sets the
      maximum web history in seconds. --open-browser opens the dashboard
      after the web server is ready; it requires --web.
      Web mode requires the optional dependencies: pip install -e ".[web]".
      The dashboard is read-only; it cannot start, stop, reconfigure or
      unload the Gufo service. Do not expose it to untrusted networks.

    KEYBOARD CONTROLS
      Q       Quit GufoMon
      R       Reset accumulated observations and history
      L       Toggle throughput LOCF
      H       Toggle the history chart legend
      Ctrl+C  Exit GufoMon

    EXAMPLES
      gufomon                              # Default terminal dashboard
      gufomon -i 2 -n 20                  # Two-second refresh, twenty samples
      gufomon --host zen:8080             # Select a Gufo instance
      gufomon --no-locf --no-legend       # Hide held samples and the legend
      gufomon --help | less               # Read this extended help
      gufomon --web                       # Launch the web dashboard
      gufomon --web --open-browser        # Open the dashboard after startup
      gufomon --web --bind 0.0.0.0 --port 8766
      gufomon --web -i 2 --history-retention 43200
""")


def resolve_host(host: Optional[str]) -> str:
    """Resolve the Gufo address from argument, environment, then default.

    Args:
        host: The ``--host`` value, when supplied.

    Returns:
        A normalised ``http(s)://`` base URL.
    """
    return url_for(host or os.environ.get('GUFO_HOST') or DEFAULT_HOST)


def build_parser() -> argparse.ArgumentParser:
    """Build the GufoMon argument parser.

    Returns:
        A configured argument parser with the extended help epilog.
    """
    parser = argparse.ArgumentParser(
        prog='gufomon',
        description='Read-only Gufo monitor with terminal and web dashboards',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_EPILOG)
    parser.add_argument('-i', '--interval', type=positive, default=5.,
                        help='refresh interval in seconds (default: 5)')
    parser.add_argument('-n', '--iterations', type=count,
                        help='number of display iterations')
    parser.add_argument('--host', default=None,
                        help='Gufo address (default: GUFO_HOST, then 127.0.0.1:8080)')
    parser.add_argument('--stale-after', type=positive, default=float('inf'),
                        help='maximum chart hold age in seconds (default: unlimited)')
    parser.add_argument('--no-locf', action='store_true',
                        help='hide carried-forward throughput chart samples')
    parser.add_argument('--no-legend', action='store_true',
                        help='hide the history chart legend')
    parser.add_argument('--version', action='version', version=f'gufomon {__version__}')
    parser.add_argument('--web', action='store_true',
                        help='launch GufoMon in web server mode')
    parser.add_argument('--open-browser', action='store_true',
                        help='open the dashboard in a browser after web server startup (requires --web)')
    parser.add_argument('--bind', default='127.0.0.1',
                        help='web server listening address (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8766,
                        help='web server listening port (default: 8766, beside OlMon)')
    parser.add_argument('--history-retention', type=positive, default=86400.,
                        help='maximum retained web history in seconds (default: 86400)')
    return parser


def _parse(args: argparse.Namespace) -> tuple[TelemetryConfig, WebConfig]:
    """Convert parsed arguments into validated configuration objects.

    Args:
        args: The parsed command-line arguments.

    Returns:
        A validated telemetry and web configuration pair.

    Raises:
        argparse.ArgumentTypeError: If a value is invalid.
    """
    telemetry = TelemetryConfig(
        base=resolve_host(args.host), interval=args.interval,
        stale_after=args.stale_after, locf=not args.no_locf,
        show_legend=not args.no_legend, iterations=args.iterations)
    web = WebConfig(enabled=args.web, bind=args.bind, port=args.port,
                    retention_seconds=args.history_retention,
                    open_browser=args.open_browser)
    if not re.match(r'^https?://[^/\s]+$', telemetry.base):
        raise argparse.ArgumentTypeError(
            'Gufo host must be an HTTP(S) address, optionally including a port')
    if web.open_browser and not web.enabled:
        raise argparse.ArgumentTypeError('--open-browser requires --web')
    if web.enabled and not 0 < web.port < 65536:
        raise argparse.ArgumentTypeError('web port must be between 1 and 65535')
    if web.retention_seconds <= 0 or not math.isfinite(web.retention_seconds):
        raise argparse.ArgumentTypeError('history retention must be a positive finite number')
    return telemetry, web


def _run_web(telemetry: TelemetryConfig, web: WebConfig) -> int:
    """Launch the web dashboard, importing web dependencies lazily.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.

    Returns:
        The process exit status.
    """
    try:
        from olmon.web.server import _reuse_gufo, serve
    except ImportError as exc:
        sys.stderr.write(
            'Web mode requires the optional dependencies (fastapi, uvicorn[standard]).\n'
            f'Install them with: python -m pip install -e ".[web]"\n'
            f'(import failed: {exc})\n')
        return 2
    if os.environ.get('INFER_INSIGHTS_REUSE_GUFOMON') == '1' and web.open_browser:
        result = _reuse_gufo(telemetry, web)
        if result is not None:
            return result
    engine = GufoTelemetryEngine(
        telemetry.base, telemetry.interval, stale_after=telemetry.stale_after,
        locf=telemetry.locf, show_legend=telemetry.show_legend,
        retention_seconds=web.retention_seconds)
    return serve(telemetry, web, identity=GUFOMON_IDENTITY, engine=engine)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run GufoMon in the mode selected by the command line.

    Args:
        argv: The argument list, defaulting to ``sys.argv[1:]``.

    Returns:
        The process exit status.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        telemetry, web = _parse(args)
    except argparse.ArgumentTypeError as exc:
        parser.error(str(exc))
    if web.enabled:
        return _run_web(telemetry, web)
    engine = GufoTelemetryEngine(
        telemetry.base, telemetry.interval, stale_after=telemetry.stale_after,
        locf=telemetry.locf, show_legend=telemetry.show_legend)
    return run_terminal(telemetry, engine=engine, identity=GUFOMON_IDENTITY)


if __name__ == '__main__':
    raise SystemExit(main())
