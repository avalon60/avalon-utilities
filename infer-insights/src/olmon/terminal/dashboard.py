"""Width-aware terminal rendering for the OLMON dashboard.

This class composes the plain-text and ANSI output. It renders data supplied
by the renderer; it does not collect or compute telemetry.
"""
# Author: clive
# Date: 2026-12-24
# Description: Render telemetry histories with explicit estimate provenance.
# Codex-assisted modified.
# Codex SDK reviewability guardrails followed.
from __future__ import annotations

import math
import textwrap
from typing import Any, Optional

from olmon.core.models import ContextScale, Quality, ThroughputSample
from olmon.identity import OLMON_IDENTITY

TERMINAL_VISIBLE_MAX = 60


class Dashboard:
    """Compose width-aware terminal rows without adding runtime dependencies."""

    palette = {
        'title': '1;97;48;5;24', 'heading': '1;38;5;81',
        'normal': '38;5;252', 'muted': '38;5;103',
        'green': '1;38;5;114', 'amber': '1;38;5;221',
        'red': '1;38;5;203', 'blue': '1;38;5;117',
        'purple': '1;38;5;141', 'rule': '38;5;60', 'empty': '38;5;239',
    }

    def __init__(self, width: int, colour: bool, unicode: bool) -> None:
        """Create a renderer for a given terminal size and capabilities.

        Args:
            width: The terminal width in columns.
            colour: Whether ANSI colour is enabled.
            unicode: Whether Unicode glyphs are supported.
        """
        self.width = max(1, min(width, 104))
        self.colour = colour
        self.unicode = unicode
        self.lines: list[str] = []

    def clean(self, value: Any) -> str:
        """Remove control characters and keep externally supplied text single-width."""
        return ''.join(c if 32 <= ord(c) < 127 else '?' for c in str(value))

    def style(self, value: str, role: str) -> str:
        """Apply one palette colour when colour output is supported."""
        return f'\x1b[{self.palette[role]}m{value}\x1b[0m' if self.colour else value

    def clip(self, value: Any, width: int) -> str:
        """Fit a plain text field to its allocated width."""
        value = self.clean(value)
        if width <= 0:
            return ''
        return value if len(value) <= width else value[:max(0, width - 1)] + '~'

    def text(self, value: Any, role: str = 'normal') -> None:
        """Append a single-width plain-text row."""
        self.lines.append(self.style(self.clip(value, self.width), role))

    def header(self, hostname: str, clock: str, rhs: str, identity=None) -> None:
        """Render the title and aligned refresh information."""
        if identity is None:
            identity = OLMON_IDENTITY
        left = f' {identity.name}  /  {hostname} '
        if len(left) + len(clock) + 2 <= self.width:
            self.text(left + clock.rjust(self.width - len(left) - 1) + ' ', 'title')
        else:
            self.text(left, 'title')
        self.text(rhs, 'muted')

    def section(self, name: str, hint: str = '') -> None:
        """Draw a section heading and visually separate it from adjacent data."""
        name = self.clip(name, self.width)
        sep = '─' if self.unicode else '-'
        hint = self.clean(hint)
        if hint and len(name) + len(hint) + 4 <= self.width:
            fill = sep * (self.width - len(name) - len(hint) - 2)
            self.lines.append(self.style(name, 'heading') + ' ' + self.style(fill, 'rule') + ' ' + self.style(hint, 'muted'))
        else:
            fill = sep * max(0, self.width - len(name) - 1)
            self.lines.append(self.style(name, 'heading') + (' ' + self.style(fill, 'rule') if fill else ''))

    def fields(self, fields: list[tuple[str, Any]], value_role: str = 'normal') -> None:
        """Lay out equally sized label/value fields, wrapping on narrow terminals."""
        if not fields:
            return
        pending = [(self.clean(label), self.clean(value)) for label, value in fields]
        while pending:
            group = []
            used = 0
            while pending:
                label, value = pending[0]
                need = len(label) + 1 + len(value)
                if group and used + 2 + need > self.width:
                    break
                group.append(pending.pop(0))
                used += need + (2 if len(group) > 1 else 0)
            extra = max(0, (self.width - used) // max(1, len(group)))
            row = []
            for label, value in group:
                label = self.clip(label, max(0, self.width - 1))
                val = self.clip(value, max(0, self.width - len(label) - 1))
                segment = self.style(label, 'muted') + ' ' + self.style(val, value_role)
                row.append(segment)
            self.lines.append((' ' * (2 + extra)).join(row))

    def rates(self, fields: list[tuple[str, str, str]]) -> None:
        """Present throughput metrics with prominent values and modest captions."""
        if self.width < 48:
            for label, value, role in fields:
                self.text(f'{label}: {value}', role)
            return
        cell = max(8, (self.width - 2 * (len(fields) - 1)) // len(fields))
        labels, values = [], []
        for label, value, role in fields:
            labels.append(self.style(self.clip(label, cell).ljust(cell), 'muted'))
            values.append(self.style(self.clip(value, cell).ljust(cell), role))
        self.lines.extend(['  '.join(labels), '  '.join(values)])

    def meter(self, label: str, value: Optional[float], detail: str) -> None:
        """Draw an accessible labelled utilisation meter and its exact value."""
        label = self.clean(label)
        detail = self.clean(detail)
        percentage = f'{value:5.1f}%' if value is not None else '   N/A'
        label_width = min(16, max(8, self.width // 5))
        available = self.width - label_width - len(percentage) - len(detail) - 5
        if available < 5:
            self.text(f'{label}: {percentage}  {detail}')
            return
        width = min(32, available)
        filled = round(max(0, min(100, value or 0)) * width / 100)
        fill, empty = ('━', '─') if self.unicode else ('#', '-')
        role = 'red' if value is not None and value >= 95 else 'amber' if value is not None and value >= 80 else 'blue'
        self.lines.append(
            self.style(self.clip(label, label_width).ljust(label_width), 'muted') + ' ' +
            self.style(fill * filled, role) + self.style(empty * (width - filled), 'empty') + '  ' +
            self.style(percentage, role if value is not None else 'muted') +
            ('  ' + self.style(detail, 'normal') if detail else '')
        )

    def dim(self, glyph: str, role: str) -> str:
        """Render a held value in its original colour, but dimmed.

        Args:
            glyph: Chart character at the corresponding magnitude.
            role: Palette role for the underlying series.

        Returns:
            Dimmed ANSI character, or a tilde in monochrome mode.
        """
        return self.style(glyph, role).replace('\x1b[1;', '\x1b[2;', 1) if self.colour else '~'

    def history_charts(
            self, samples: list[ThroughputSample], interval: float, locf: bool = True,
            stale_after: float = math.inf, context_scale: Optional[ContextScale] = None,
            show_legend: bool = True) -> None:
        """Plot synchronised throughput and estimated context utilisation.

        Args:
            samples: The visible history samples, oldest first.
            interval: Configured refresh interval in seconds.
            locf: Whether to display carried-forward throughput samples.
            stale_after: Maximum hold age in seconds.
            context_scale: The adaptive context axis range.
            show_legend: Whether to display the chart legend.
        """
        if self.width >= 55:
            label_width, scale_width = 15, 15
        elif self.width >= 40:
            label_width, scale_width = 10, 13
        else:
            label_width, scale_width = 7, 10
        chart_width = min(len(samples), TERMINAL_VISIBLE_MAX, self.width - label_width - scale_width - 2)
        if chart_width < 1:
            self.section('HISTORY')
            self.text('Terminal too narrow', 'muted')
            return
        samples = samples[-chart_width:]
        mode = ('LOCF: ON (unlimited)' if math.isinf(stale_after)
                else f'LOCF: ON ({stale_after:g}s)') if locf else 'LOCF: OFF'
        hint = f'{len(samples)}/{chart_width} | {interval:g}s | {mode}'
        if len(hint) + 11 > self.width:
            hint = mode
        if len(hint) + 11 > self.width:
            self.text(mode, 'muted')
        self.section('HISTORY', hint)
        rates = [None if s.generation_quality == Quality.CARRIED_FORWARD and not locf else s.generation
                 for s in samples]
        contexts = [s.context for s in samples]
        stale_contexts = [s.context_quality == Quality.CARRIED_FORWARD for s in samples]
        maximum = max((v for v in rates if v is not None), default=0.)
        maximum = max(1., maximum)
        chars = '▁▂▃▄▅▆▇█' if self.unicode else '.:-=+*#@'

        def row(label: str, values: list[Optional[float]], floor: float, ceiling: float,
                scale: str, role: str, stale: Optional[list[bool]] = None,
                held: Optional[list[bool]] = None,
                rebuilt: Optional[list[bool]] = None) -> None:
            """Render one chart row, preserving unknown observations as gaps."""
            cells = [self.style(' ', 'muted')]
            for index, value in enumerate(values):
                if value is None:
                    cells.append(self.style('?', 'muted'))
                    continue
                idx = max(0, min(7, round((value - floor) / (ceiling - floor) * 7)))
                glyph = '_' if value == 0 and floor == 0 else chars[idx]
                is_held = ((held is not None and held[index]) or
                           (stale is not None and stale[index]))
                if rebuilt is not None and rebuilt[index]:
                    cells.append(self.style(glyph if self.colour else 'r', 'purple'))
                elif is_held:
                    cells.append(self.dim(glyph, role))
                else:
                    cells.append(self.style(glyph, role))
            self.lines.append(
                self.style(self.clip(label, label_width).ljust(label_width), 'muted') + ' ' +
                ''.join(cells) + ' ' +
                self.style(self.clip(scale, scale_width).rjust(scale_width), 'muted'))

        row('Generation rate' if label_width >= 15 else 'Generation' if label_width >= 10 else 'Gen t/s', rates,
            0., maximum, f'0-{maximum:.1f} t/s' if any(v is not None for v in rates) else 'N/A',
            'green', held=[s.generation_quality == Quality.CARRIED_FORWARD for s in samples])
        prefill = [None if s.prefill_quality == Quality.CARRIED_FORWARD and not locf else s.prefill
                   for s in samples]
        prefill_max = max(1., max((v for v in prefill if v is not None), default=0.))
        row('Prefill rate' if label_width >= 15 else 'Prefill', prefill, 0., prefill_max,
            f'0-{prefill_max:.1f} t/s' if any(v is not None for v in prefill) else 'N/A', 'amber',
            held=[s.prefill_quality == Quality.CARRIED_FORWARD for s in samples],
            rebuilt=[s.prefill_quality == Quality.RECONSTRUCTED for s in samples])
        if context_scale is not None:
            lo, hi = context_scale.low, context_scale.high
            latest_text = ('~' if context_scale.latest_stale else '') + (
                f'{context_scale.latest:.2f}%' if context_scale.latest is not None else 'N/A')
        else:
            lo, hi = 0., 100.
            latest_text = 'N/A'
        context_label = 'Context usage' if label_width >= 15 else 'Context' if label_width >= 10 else 'Ctx %'
        row(context_label, contexts, lo, hi, latest_text, 'blue', stale_contexts)
        if context_scale is not None:
            self.text(f'Context scale: {context_scale.low:.1f}-{context_scale.high:.1f}%', 'muted')
        else:
            self.text('Context scale: N/A', 'muted')
        if show_legend:
            self.history_legend()

    def history_legend(self) -> None:
        """Append a width-aware legend for every history chart encoding."""
        self.text('CHART LEGEND', 'heading')
        bar = '█' if self.unicode else '@'
        entries = [
            (bar, self.style(bar, 'green'), 'Observed generation'),
            (bar, self.style(bar, 'amber'), 'Observed prefill'),
            (bar if self.colour else 'r', self.style(bar if self.colour else 'r', 'purple'), 'Reconstructed prefill average'),
            (bar, self.style(bar, 'blue'), 'Estimated context'),
            (bar if self.colour else '~', self.dim(bar, 'green'), 'Held generation (LOCF)'),
            (bar if self.colour else '~', self.dim(bar, 'amber'), 'Held prefill (LOCF)'),
            (bar if self.colour else '~', self.dim(bar, 'blue'), 'Estimated context (LOCF)'),
            ('_', self.style('_', 'muted'), 'Zero'),
            ('?', self.style('?', 'muted'), 'Unknown'),
            ('~', self.style('~', 'muted'), 'Estimate prefix or monochrome held'),
            ('[ ]', self.style('[ ]', 'muted'), 'Unfilled history'),
        ]
        self.text('Context: fresh estimate; LOCF: retained estimate; gaps: unknown.', 'muted')
        parts: list[str] = []
        used = 0
        for marker, styled, description in entries:
            length = len(marker) + 1 + len(description)
            if parts and used + 3 + length > self.width:
                self.lines.append('   '.join(parts))
                parts, used = [], 0
            if length > self.width:
                wrapped = textwrap.wrap(marker + ' ' + description, width=self.width)
                for line in wrapped:
                    self.text(line, 'muted')
                continue
            used += length + (3 if parts else 0)
            parts.append(styled + ' ' + self.style(description, 'muted'))
        if parts:
            self.lines.append('   '.join(parts))

    def finish(self, height: Optional[int]) -> list[str]:
        """Keep exit controls visible even when the terminal height is limited."""
        footer = self.style(self.clip(' Q Quit   R Reset   L LOCF   H Legend   Ctrl+C Exit', self.width), 'muted')
        if height is not None and len(self.lines) + 1 > height:
            if height <= 1:
                return [footer]
            self.lines = self.lines[:max(0, height - 2)]
            self.text('More details: enlarge terminal window', 'amber')
        return self.lines + [footer]
