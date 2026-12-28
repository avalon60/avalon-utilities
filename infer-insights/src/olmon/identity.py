# Author: clive
# Date: 2026-12-27
# Modified: 2026-12-28 - added context_runtime_label and
# context_used_basis; GufoMon's context notes now distinguish advertised
# from runtime capacity and state the utilisation denominator.
# Description: Display identity objects for the applications sharing this package.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Display identities for the monitor applications in this package.

The ``infer-insights`` package ships more than one branded application
(OlMon for Ollama, GufoMon for Gufo) over one shared telemetry core. Each
application declares its user-facing strings here so presentation code never
branches on the engine type: it consumes a snapshot plus an identity.

``OLMON_IDENTITY`` reproduces the strings the dashboards have always shown;
``GUFOMON_IDENTITY`` supplies the GufoMon equivalents. Both are safe defaults
everywhere in the presentation layers.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class AppIdentity:
    """The user-facing identity of one monitor application.

    Attributes:
        name: Display name used in titles, headers and the brand.
        tagline: Short description shown beneath the brand.
        page_title: The browser document title.
        engine: The monitored engine's name (used in the terminal header).
        endpoint_label: Label for the monitored service endpoint.
        version_label: Label for the reported service version.
        journal_label: Label for the telemetry collection status.
        models_heading: Heading for the model section.
        models_unit: Count noun used in the model section hint.
        models_empty: Message shown when the model list is empty.
        idle_hint: Message shown when no inference activity is reported.
        export_prefix: Prefix of history export filenames.
        request_column: Heading for the workload identity column.
        request_heading: Terminal template for one workload row's heading;
            formatted with ``runner``, ``slot``, ``task``, ``state`` and
            ``label``.
        gen_basis: Tooltip description of the generation series' basis.
        avg_label: Terminal label for the average generation rate. OlMon's
            average is per-request; GufoMon's is a lifetime aggregate, so
            the labels differ to stay honest about the basis.
        avg_column: Web table column heading for the same series.
        rate_notes: Tooltip texts for the workload table rate columns,
            keyed by ``current``, ``rolling``, ``average`` and ``peak``.
            Missing keys fall back to engine-neutral texts in the web layer.
        context_basis: Short note explaining the context capacity sources,
            shown under the model section and used as the capacity column
            tooltip. Empty omits the note.
        context_runtime_label: Label for the effective runtime capacity in
            the model capacity display, distinguishing it from the
            advertised capacity. Empty keeps the single-value display.
        context_used_basis: Tooltip for the context-used column explaining
            the percentage's denominator. Empty keeps the engine-neutral
            bundled text.
        legend_notes: Replacement texts for dashboard legend entries, keyed
            by the target element id. Empty keeps the bundled texts.
    """

    name: str
    tagline: str
    page_title: str
    engine: str
    endpoint_label: str
    version_label: str
    journal_label: str
    models_heading: str
    models_unit: str
    models_empty: str
    idle_hint: str
    export_prefix: str
    request_column: str
    request_heading: str
    gen_basis: str
    avg_label: str
    avg_column: str
    context_basis: str
    context_runtime_label: str = ''
    context_used_basis: str = ''
    rate_notes: dict = field(default_factory=dict)
    legend_notes: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the identity into a JSON-compatible structure.

        Returns:
            A dictionary suitable for JSON encoding.
        """
        return asdict(self)


OLMON_IDENTITY = AppIdentity(
    name='OlMon',
    tagline='Ollama monitor',
    page_title='OlMon — Ollama Monitor',
    engine='Ollama',
    endpoint_label='Ollama endpoint',
    version_label='Ollama version',
    journal_label='Journal',
    models_heading='Loaded models',
    models_unit='loaded',
    models_empty='No model loaded',
    idle_hint='Waiting for a generation request in the Ollama journal.',
    export_prefix='olmon-history',
    request_column='Runner / Slot / Task',
    request_heading='Runner {runner}  /  Slot {slot}  /  Task {task}  /  {state} ({label})',
    gen_basis='runner rolling rate',
    avg_label='REQUEST AVG',
    avg_column='Request average',
    rate_notes={
        'current': 'Most recent measured rate for this runner.',
        'rolling': 'Rate across the retained 60-second window.',
        'average': 'Average rate over the request.',
        'peak': 'Highest observed rate since the monitor started or was reset.',
    },
    context_basis='',
)

GUFOMON_IDENTITY = AppIdentity(
    name='GufoMon',
    tagline='Gufo monitor',
    page_title='GufoMon — Gufo Monitor',
    engine='Gufo',
    endpoint_label='Gufo endpoint',
    version_label='Gufo version',
    journal_label='Poll',
    models_heading='Served models',
    models_unit='served',
    models_empty='No model served',
    idle_hint='No inference activity reported by Gufo.',
    export_prefix='gufomon-history',
    request_column='Workload',
    request_heading='Aggregate workload  /  {state} ({label})',
    gen_basis='counter-derived rate',
    avg_label='LIFETIME AVG',
    avg_column='Lifetime average',
    rate_notes={
        'current': 'Counter-derived rate over the latest poll interval.',
        'rolling': 'Counter-derived rate across the retained 60-second '
                   'window.',
        'average': 'Lifetime average since server start: cumulative '
                   'generated tokens divided by cumulative decode time. '
                   'Not a per-request figure.',
        'peak': 'Highest poll-interval rate since the monitor started or '
                'was reset (R). Bursts shorter than one poll interval are '
                'averaged out, so this can read below server-reported '
                'speeds.',
    },
    context_basis=('The advertised capacity comes from the model entry; the '
                   'runtime capacity is what the server actually runs with '
                   '(GET /props) and is the basis of all utilisation. '
                   'Configured, per-slot and harness limits are not exposed.'),
    context_runtime_label='runtime',
    context_used_basis=('In-flight context tokens; the percentage is '
                        'measured against the server’s effective runtime '
                        'capacity (per-session runtime context multiplied by '
                        'the session count), never the advertised capacity.'),
    legend_notes={
        'legendGen': 'Rate measured from Gufo’s generated-token counter over '
                     'each poll interval.',
        'legendRecon': 'GufoMon measures prefill from counter deltas. Gufo '
                       'reports no prompt averages to reconstruct from, so '
                       'this series stays empty.',
        'legendContext': 'The solid blue line shows Gufo’s reported in-flight '
                         'KV-cache usage as a percentage of context capacity. '
                         'It excludes retained cache and understates total '
                         'residency.',
        'legendContextLocf': 'GufoMon never carries context forward; a gap '
                             'means the KV-cache ratio was unavailable. The '
                             'LOCF button and time limit apply only to '
                             'generation and prefill.',
        'legendZero': 'GufoMon measured zero for this interval. Look for a '
                      'tiny bar at 0 tokens per second or a blue dot at 0%. '
                      'Hover to see “confirmed zero”.',
        'legendGap': 'GufoMon took a sample but has no value to show for '
                     'this chart.',
        'legendEmpty': 'GufoMon has no samples for this period. Collection '
                       'continues while the view is paused or disconnected.',
        'legendLocf': 'GufoMon repeats a previous value when a poll fails. '
                      'For generation and prefill, this stops when the age '
                      'limit expires or you switch LOCF off.',
    },
)