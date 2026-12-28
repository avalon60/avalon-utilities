"""Command-line interface for OLMON.

Preserves the existing terminal command-line behaviour and adds the optional
web dashboard options. Terminal mode requires only the standard library; web
mode additionally requires the optional ``web`` dependencies, imported lazily
so that their absence does not affect terminal operation.
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import sys
import textwrap
import time
from typing import Optional, Sequence

from olmon import __version__
from olmon.config import (
    WebConfig,
    TelemetryConfig,
    address,
    count,
    positive,
    url_for,
    validate_config,
)
from olmon.core.telemetry import TelemetryEngine
from olmon.identity import OLMON_IDENTITY
from olmon.terminal.controls import KEY_LEGEND, KEY_LOCf, KEY_QUIT, KEY_RESET, KeyHandler
from olmon.terminal.renderer import render

_EPILOG = textwrap.dedent("""\
    TERMINAL DASHBOARD

    Header
      Hostname, local time, Ollama version, API address, refresh interval and
      sample number. ONLINE/OFFLINE indicates API reachability. Activity is
      inferred from journal events; quiet generation may indicate a stall but
      does not prove one.

    LOADED MODELS
      Quant.       Model quantisation.
      Loaded       Reported model allocation in binary units.
      Allocation   Reported GPU/CPU allocation split.
      Context      Configured context capacity in tokens.
      Used         Estimated occupied context, not a direct KV-cache reading.
                   Last used is a retained estimate.
      Keep-alive   Time remaining until reported model expiry.

    INFERENCE
      Journal      Status of the local Ollama journal follower.
      Runner/Slot/Task identify the request being monitored.
      CURRENT      Latest generation rate when sufficiently recent.
      LAST RATE    Last reported generation rate, when not current.
      60s OBSERVED Generation rate from recent token counters.
      REQUEST AVG  Reported average generation rate for the request.
      PEAK         Highest observed generation rate since reset.
      Tokens       Reported generated token count.
      Duration     Elapsed time for an active request with a known start.

    PREFILL / PROMPT EVALUATION
      LIVE EST.     Rate estimated from incremental prompt counters.
      REPORTED AVG  Average rate reported by Ollama for prompt evaluation.
      PEAK OBSERVED Highest recorded prefill rate since reset.
      Evaluated     Number of prompt tokens reported as evaluated.
      Prefill time  Reported prompt evaluation duration.
      Prompt position  Latest reported prompt processing position.

    HISTORY
      Each column represents one refresh sample, oldest on the left. The
      terminal shows at most 60 samples. Generation and Prefill rows use
      separate automatic scales shown at the right. Context uses an adaptive
      percentage scale displayed below the charts to reveal small changes.

    CHART LEGEND
      Green       Observed runner generation rate.
      Yellow      Observed prefill from counter changes over journal time.
      Purple      Reported prefill average attributed to an eligible interval.
      Blue        Point-in-time context estimate.

      Prefill shows tokens/s whilst active, including partial intervals.
      Insufficient or ambiguous journal evidence can leave gaps.

      Dim green   Held generation (LOCF)
      Dim yellow  Held prefill (LOCF)
      Dim blue    Estimated context (LOCF)
      _           Known zero on a zero-based scale
      ?           Unknown sample; no usable value is available
      ~           Estimate prefix or monochrome held value

    LOCF (LAST OBSERVATION CARRIED FORWARD)
      Ollama journal events do not necessarily arrive at every refresh. LOCF
      retains the most recent usable value when a new observation is missing.
      Dimmed bars distinguish these values from observations. A carried-forward
      value is not a new measurement. --stale-after limits holds in seconds;
      --no-locf or L hides held throughput samples. Context retention is
      separate and is not disabled by these settings.

    WEB MODE
      --web launches an optional browser dashboard that consumes the same
      telemetry core. It binds to 127.0.0.1 by default; use --bind to listen
      on another interface (for example a LAN address) and --port to change
      the port. --history-retention sets the maximum web history in seconds.
      --open-browser opens the dashboard after the web server is ready.
      It requires --web; browsers are never opened by default.
      Web mode requires the optional dependencies: pip install -e ".[web]".
      The dashboard is read-only; it cannot load or unload models or change
      Ollama configuration. Do not expose it to untrusted networks.

    KEYBOARD CONTROLS
      Q       Quit OLMON
      R       Reset accumulated observations and history
      L       Toggle throughput LOCF
      H       Toggle the history chart legend
      Ctrl+C  Exit OLMON

    EXAMPLES
      olmon                              # Default terminal dashboard
      olmon -i 2 -n 20                   # Two-second refresh, twenty samples
      olmon --host zen:11434             # Select an API endpoint
      olmon --no-locf --no-legend        # Hide held samples and the legend
      olmon --help | less                # Read this extended help
      olmon --web                        # Launch the web dashboard
      olmon --web --open-browser         # Open the dashboard after startup
      olmon --web --bind 0.0.0.0 --port 8765
      olmon --web -i 2 --history-retention 43200
""")


def build_parser() -> argparse.ArgumentParser:
    """Build the OLMON argument parser.

    Returns:
        A configured argument parser with the extended help epilog.
    """
    parser = argparse.ArgumentParser(
        description='Read-only Ollama monitor with terminal and web dashboards',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=_EPILOG)
    parser.add_argument('-i', '--interval', type=positive, default=5.,
                        help='refresh interval in seconds (default: 5)')
    parser.add_argument('-n', '--iterations', type=count,
                        help='number of display iterations')
    parser.add_argument('--host', default=address(),
                        help='Ollama address (default: OLLAMA_HOST, service config, then localhost)')
    parser.add_argument('--stale-after', type=positive, default=float('inf'),
                        help='maximum chart hold age in seconds (default: unlimited)')
    parser.add_argument('--no-locf', action='store_true',
                        help='hide carried-forward throughput chart samples')
    parser.add_argument('--no-legend', action='store_true',
                        help='hide the history chart legend')
    parser.add_argument('--version', action='version', version=f'olmon {__version__}')
    parser.add_argument('--web', action='store_true',
                        help='launch OLMON in web server mode')
    parser.add_argument('--open-browser', action='store_true',
                        help='open the dashboard in a browser after web server startup (requires --web)')
    parser.add_argument('--bind', default='127.0.0.1',
                        help='web server listening address (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8765,
                        help='web server listening port (default: 8765)')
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
        SystemExit: Through the parser if the arguments are invalid.
    """
    telemetry = TelemetryConfig(
        base=url_for(args.host, default_port=11434), interval=args.interval, stale_after=args.stale_after,
        locf=not args.no_locf, show_legend=not args.no_legend, iterations=args.iterations)
    web = WebConfig(enabled=args.web, bind=args.bind, port=args.port,
                    retention_seconds=args.history_retention, open_browser=args.open_browser)
    validate_config(telemetry, web)
    return telemetry, web


def run_terminal(config: TelemetryConfig, engine=None, identity=None) -> int:
    """Run the terminal dashboard until quit or the iteration limit.

    The loop is shared by every application in this package: callers may
    supply their own telemetry engine and display identity. The defaults
    reproduce OlMon's behaviour exactly.

    Args:
        config: The terminal and telemetry configuration.
        engine: Optional pre-built telemetry engine; defaults to the Ollama
            engine for ``config.base``.
        identity: Optional display identity; defaults to OlMon.

    Returns:
        The process exit status.
    """
    if engine is None:
        engine = TelemetryEngine(config.base, config.interval,
                                 stale_after=config.stale_after, locf=config.locf,
                                 show_legend=config.show_legend)
    if identity is None:
        identity = OLMON_IDENTITY
    interactive = sys.stdout.isatty()
    keys = KeyHandler(sys.stdin)
    stop = False
    locf = config.locf
    show_legend = config.show_legend

    def finish(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    old_sig = signal.signal(signal.SIGTERM, finish)
    try:
        keys.enter()
        if interactive:
            sys.stdout.write('\x1b[?1049h\x1b[?25l')

        def draw() -> None:
            """Redraw display preferences from the current sample."""
            lines = render(
                snapshot,
                width=max(1, dimensions.columns - 1) if interactive else 88,
                height=dimensions.lines if interactive else None,
                colour=colour, unicode=unicode, locf=locf, show_legend=show_legend,
                stale_after=config.stale_after, identity=identity)
            if interactive:
                sys.stdout.write('\x1b[H' + '\n'.join('\x1b[2K' + line for line in lines) + '\x1b[J')
            else:
                sys.stdout.write('\n'.join(lines) + '\n\n')
            sys.stdout.flush()

        iteration = 0
        while not stop:
            iteration += 1
            dimensions = shutil.get_terminal_size((88, 24))
            colour = (interactive and 'NO_COLOR' not in os.environ
                      and os.environ.get('TERM') != 'dumb')
            unicode = interactive and 'utf' in (sys.stdout.encoding or '').lower()
            snapshot = engine.snapshot(iteration)
            draw()
            if config.iterations and iteration >= config.iterations:
                break
            deadline = time.monotonic() + config.interval
            while not stop and time.monotonic() < deadline:
                wait = min(0.2, max(0, deadline - time.monotonic()))
                if keys.enabled:
                    key = keys.read_key(wait)
                    if key == KEY_QUIT:
                        stop = True
                    elif key == KEY_RESET:
                        engine.reset()
                        break
                    elif key == KEY_LOCf:
                        locf = not locf
                        draw()
                    elif key == KEY_LEGEND:
                        show_legend = not show_legend
                        draw()
                else:
                    time.sleep(wait)
    except KeyboardInterrupt:
        pass
    finally:
        engine.close()
        keys.exit()
        if interactive:
            sys.stdout.write('\x1b[?25h\x1b[?1049l')
            sys.stdout.flush()
        signal.signal(signal.SIGTERM, old_sig)
    return 0


def _run_web(telemetry: TelemetryConfig, web: WebConfig) -> int:
    """Launch the optional web dashboard, importing web dependencies lazily.

    Args:
        telemetry: The telemetry configuration.
        web: The web configuration.

    Returns:
        The process exit status.

    Raises:
        SystemExit: With a diagnostic if the web dependencies are missing.
    """
    try:
        from olmon.web.server import serve
    except ImportError as exc:
        sys.stderr.write(
            'Web mode requires the optional dependencies (fastapi, uvicorn[standard]).\n'
            f'Install them with: python -m pip install -e ".[web]"\n'
            f'(import failed: {exc})\n')
        return 2
    return serve(telemetry, web)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run OLMON in the mode selected by the command line.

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
    return run_terminal(telemetry)


if __name__ == '__main__':
    raise SystemExit(main())
