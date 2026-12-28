# Author: clive
# Date: 2026-12-28
# Description: Model context display distinguishes advertised from runtime
# capacity when the identity supplies a runtime label.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Compose terminal dashboard output from a shared telemetry snapshot.

This module performs presentation only. All monitoring and statistical
processing has already been done by the telemetry core, so terminal and web
presentations remain consistent.
"""
from __future__ import annotations

import math
import textwrap
from typing import Any, Optional

from olmon.core.formatting import size
from olmon.core.models import RequestInfo, ResourceReading, Snapshot
from olmon.identity import OLMON_IDENTITY
from olmon.terminal.dashboard import Dashboard


def _fmt(value: Optional[float]) -> str:
    """Format a rate for display, or ``N/A`` when unavailable."""
    return f'{value:.1f} t/s' if isinstance(value, (int, float)) else 'N/A'


def _number(value: Optional[int]) -> str:
    """Format a token count, or ``N/A`` when unavailable."""
    return f'{value:,}' if isinstance(value, int) else 'N/A'


def _stat_text(row: ResourceReading) -> str:
    """Format one engine statistics row for the terminal.

    Args:
        row: A :class:`ResourceReading` statistics row.

    Returns:
        A single-line ``label: value  detail`` string.
    """
    value = row.value
    if row.kind == 'percent':
        shown = f'{value:.1f}%' if value is not None else 'N/A'
    elif row.kind == 'count':
        shown = f'{value:,.0f}' if value is not None else 'N/A'
    elif row.kind == 'seconds':
        shown = f'{value:.3f}s' if value is not None else 'N/A'
    elif row.kind == 'rate':
        shown = f'{value:.1f} t/s' if value is not None else 'N/A'
    else:
        shown = 'N/A' if value is None else str(value)
    return f'{row.label}: {shown}' + (f'  {row.detail}' if row.detail else '')


def _capacity_text(model: Any, identity) -> str:
    """Format the model's context capacity for display.

    When the identity supplies a runtime label, the advertised and runtime
    capacities are shown distinctly and an unknown runtime capacity stays
    ``N/A`` — the advertised value is never presented as effective. Without
    a label (OlMon), the single advertised value is shown as before.

    Args:
        model: A :class:`ModelInfo` from the snapshot.
        identity: The application display identity.

    Returns:
        The capacity text for the Context field.
    """
    advertised = f'{model.context_length:,}' if model.context_length else 'N/A'
    if not identity.context_runtime_label:
        return f'{model.context_length:,} tokens' if model.context_length else 'N/A'
    label = identity.context_runtime_label
    # The dashboard transliterates non-ASCII to '?', so the separator is
    # plain ASCII here even though the web layer uses a middle dot.
    if not model.context_capacity_runtime:
        return f'{advertised} advertised | {label} N/A'
    runtime = f'{model.context_capacity_runtime:,} {label} tokens'
    if model.context_sessions:
        sessions = model.context_sessions
        runtime += f' ({sessions} session{"s" if sessions != 1 else ""})'
    return f'{advertised} advertised | {runtime}'


def _render_model(d: Dashboard, model: Any, identity) -> None:
    """Render one loaded model's identity and context estimate.

    Args:
        d: The dashboard being composed.
        model: A :class:`ModelInfo` from the snapshot.
        identity: The application display identity supplying the context note.
    """
    d.text(model.name, 'blue')
    d.fields([
        ('Quant.', model.quantization),
        ('Loaded', size(model.size)),
        ('Allocation', model.allocation or 'N/A'),
    ])
    capacity_text = _capacity_text(model, identity)
    if model.context_used is not None and model.context_percent is not None:
        used_text = f'~{model.context_used:,} ({model.context_percent:.2f}%)'
    elif model.context_percent is not None:
        # The server normalises the ratio by its own effective context, so
        # the percentage stays meaningful even when the token estimate
        # cannot be computed; the tokens themselves stay unknown.
        used_text = f'{model.context_percent:.2f}% (tokens unknown)'
    else:
        used_text = 'Unknown'
    used_label = 'Last used' if model.context_quality == 'retained' else 'Used'
    d.fields([('Context', capacity_text), (used_label, used_text), ('Keep-alive', model.keep_alive)])
    if identity.context_basis:
        # Wrap rather than clip: the basis note can exceed one terminal row.
        for line in textwrap.wrap(identity.context_basis, width=d.width):
            d.text(line, 'muted')


def _render_request(d: Dashboard, req: RequestInfo, identity) -> None:
    """Render one inference request's throughput and prefill statistics.

    Args:
        d: The dashboard being composed.
        req: A :class:`RequestInfo` from the snapshot.
        identity: The application display identity supplying the heading.
    """
    live = req.label == 'live'
    d.text(identity.request_heading.format(
        runner=req.runner, slot=req.slot, task=req.task,
        state=req.state, label=req.label), 'muted')
    d.rates([
        ('CURRENT' if live else 'LAST RATE', _fmt(req.current), 'green' if live else 'muted'),
        ('60s OBSERVED', _fmt(req.rolling), 'blue'),
        (identity.avg_label, _fmt(req.average), 'normal'),
        ('PEAK', _fmt(req.peak), 'blue'),
    ])
    d.fields([
        ('Tokens', _number(req.tokens)),
        ('Duration', req.duration or 'N/A'),
    ])
    d.text('PREFILL / PROMPT EVALUATION', 'heading')
    d.rates([
        ('LIVE EST.', _fmt(req.prefill_live), 'amber'),
        ('REPORTED AVG', _fmt(req.prefill_reported), 'normal'),
        ('PEAK OBSERVED', _fmt(req.prefill_peak), 'blue'),
    ])
    d.fields([
        ('Evaluated', _number(req.prompt_tokens)),
        ('Prefill time', f'{req.prompt_seconds:.2f}s' if req.prompt_seconds is not None else 'N/A'),
        ('Prompt position', _number(req.prompt_position)),
    ])
    d.text(f'Last generation: {req.last_age or "N/A"} | {req.attribution}', 'muted')
    if req.context_used is not None and req.context_capacity and req.context_percent is not None:
        d.meter('Request context', req.context_percent,
                f'{req.context_used:,} / {req.context_capacity:,} (estimate)')


def render(snapshot: Snapshot, width: int = 88, height: Optional[int] = None,
           colour: bool = False, unicode: bool = False,
           locf: bool = True, show_legend: bool = True,
           stale_after: float = math.inf, identity=None) -> list[str]:
    """Compose the dashboard lines for one snapshot.

    Args:
        snapshot: The interpreted telemetry snapshot to render.
        width: The terminal width in columns.
        height: The terminal height in rows, when known.
        colour: Whether ANSI colour is enabled.
        unicode: Whether Unicode glyphs are supported.
        locf: Whether carried-forward throughput samples are shown.
        show_legend: Whether the chart legend is shown.
        stale_after: Maximum hold age in seconds, shown in the LOCF hint.
        identity: Optional display identity; defaults to OlMon.

    Returns:
        The composed dashboard lines, including the footer.
    """
    if identity is None:
        identity = OLMON_IDENTITY
    host = snapshot.host
    d = Dashboard(width, colour, unicode)
    d.header(host.hostname, host.clock,
             f'{identity.engine} {host.version} | {host.endpoint} | '
             f'Refresh {host.refresh_interval:g}s | Sample {host.sample}',
             identity)
    d.text(f'{"ONLINE" if host.online else "OFFLINE"}  /  {host.activity}', host.activity_role)

    d.section(identity.models_heading.upper(),
              f'{len(snapshot.models)} {identity.models_unit}')
    if not snapshot.models:
        d.text(identity.models_empty if host.online else 'Model information unavailable',
               'muted')
    for model in snapshot.models:
        _render_model(d, model, identity)

    d.section('INFERENCE', f'{identity.journal_label}: {host.journal_status}')
    if not snapshot.requests:
        d.rates([('CURRENT', 'N/A', 'muted'), ('60s OBSERVED', 'N/A', 'muted'),
                 (identity.avg_label, 'N/A', 'muted'), ('PEAK', 'N/A', 'muted')])
        d.text(identity.idle_hint, 'muted')
    else:
        for req in snapshot.requests:
            _render_request(d, req, identity)

    d.history_charts(snapshot.history, host.refresh_interval, locf=locf,
                     show_legend=show_legend, context_scale=snapshot.context_scale,
                     stale_after=stale_after)

    d.section('SYSTEM RESOURCES', snapshot.shared_ram_warning)
    for reading in snapshot.resources:
        d.meter(reading.label, reading.value, reading.detail)
    if snapshot.shared_ram_warning and len('SYSTEM RESOURCES') + len(snapshot.shared_ram_warning) + 4 > d.width:
        d.text(snapshot.shared_ram_warning, 'muted')

    if snapshot.stats:
        d.section('STATISTICS')
        for row in snapshot.stats:
            d.text(_stat_text(row))
    return d.finish(height)
