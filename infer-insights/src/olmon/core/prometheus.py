"""Minimal Prometheus text-format parsing for read-only monitors.

Gufo serves metrics at ``/metrics`` in the Prometheus text exposition
format (version 0.0.4). Metric names may contain colons (for example
``llamacpp:tokens_predicted_total``), which generic examples often miss.
This module parses just enough of the format for monitoring: sample
values, labels, counters, gauges and histogram aggregates. Malformed
input degrades to "metric absent" rather than raising, because a partial
scrape must never be presented as complete telemetry.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Optional

# A metric line is "name{labels} value [timestamp]". Names may contain
# colons; label values are double-quoted with backslash escapes.
_SAMPLE_RE = re.compile(
    r'^([a-zA-Z_:][a-zA-Z0-9_:]*)'          # metric name
    r'(?:\{([^}]*)\})?'                     # optional label block
    r'\s+(\S+)'                             # value
    r'(?:\s+(\S+))?\s*$')                   # optional timestamp
_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')
_ESCAPES = {'n': '\n', '\\': '\\', '"': '"'}


def _unquote(value: str) -> str:
    """Resolve backslash escapes inside a Prometheus label value."""
    out: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == '\\' and index + 1 < len(value):
            out.append(_ESCAPES.get(value[index + 1], value[index + 1]))
            index += 2
        else:
            out.append(char)
            index += 1
    return ''.join(out)


def _parse_value(text: str) -> Optional[float]:
    """Parse a Prometheus sample value, mapping the special forms."""
    try:
        if text in ('+Inf', 'Inf'):
            return math.inf
        if text == '-Inf':
            return -math.inf
        if text == 'NaN':
            return math.nan
        return float(text)
    except ValueError:
        return None


@dataclass
class MetricFamily:
    """One parsed metric: its metadata and every labelled sample."""

    name: str
    help: str = ''
    type: str = 'untyped'
    # Samples keyed by their rendered label block ("a=\\"1\\",b=\\"2\\"" or
    # "" for an unlabelled series). Histogram _bucket/_sum/_count series
    # are stored alongside ordinary samples under their full label block.
    samples: dict[str, float] = field(default_factory=dict)
    # Histogram aggregate views, populated when the family exposes them.
    buckets: dict[float, float] = field(default_factory=dict)
    sum: Optional[float] = None
    count: Optional[float] = None

    def scalar(self) -> Optional[float]:
        """Return the value of the single unlabelled series, if present."""
        return self.samples.get('')

    def labelled(self, **labels: str) -> Optional[float]:
        """Return one labelled series value, or ``None`` when absent."""
        return self.samples.get(_render_labels(labels))

    def histogram_mean(self) -> Optional[float]:
        """Return the cumulative mean (sum/count), or ``None``."""
        if (self.sum is not None and self.count is not None
                and self.count > 0 and math.isfinite(self.sum)):
            return self.sum / self.count
        return None

    def upper_quantile(self, fraction: float) -> Optional[float]:
        """Estimate the largest bucket boundary holding ``fraction``.

        Bucket boundaries are coarse, so this is an estimate, not an exact
        quantile. Returns ``None`` when no histogram buckets exist.
        """
        if not self.buckets:
            return None
        total = self.buckets.get(math.inf)
        if total is None or total <= 0:
            return None
        target = fraction * total
        for boundary in sorted(b for b in self.buckets if math.isfinite(b)):
            if self.buckets[boundary] >= target:
                return boundary
        return math.inf


def _render_labels(labels: dict[str, str]) -> str:
    """Render labels in the canonical sorted form used as sample keys."""
    return ','.join(f'{key}="{value}"' for key, value in sorted(labels.items()))


def parse_prometheus(text: str) -> dict[str, MetricFamily]:
    """Parse Prometheus text exposition into metric families.

    Args:
        text: The raw ``/metrics`` response body.

    Returns:
        A mapping of metric name to :class:`MetricFamily`. Unparseable
        lines are skipped; families keep whatever valid samples they have.
    """
    families: dict[str, MetricFamily] = {}

    def family(name: str) -> MetricFamily:
        return families.setdefault(name, MetricFamily(name=name))

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('#'):
            parts = line[1:].split(None, 2)
            if len(parts) >= 2 and parts[0] == 'HELP':
                target = family(parts[1])
                target.help = parts[2] if len(parts) > 2 else ''
            elif len(parts) >= 2 and parts[0] == 'TYPE':
                family(parts[1]).type = parts[2] if len(parts) > 2 else 'untyped'
            continue
        match = _SAMPLE_RE.match(line)
        if not match:
            continue
        name, label_block, raw_value = match.group(1), match.group(2), match.group(3)
        value = _parse_value(raw_value)
        if value is None:
            continue
        target = family(name)
        if label_block:
            labels = {key: _unquote(raw)
                      for key, raw in _LABEL_RE.findall(label_block)}
            key = _render_labels(labels)
            upper = {label.lower(): label for label in labels}
            if upper.get('le') in labels:
                boundary = math.inf if labels[upper['le']] in ('+Inf', 'Inf') \
                    else float(labels[upper['le']])
                if math.isfinite(boundary) or labels[upper['le']] in ('+Inf', 'Inf'):
                    target.buckets[boundary] = value
                continue
            target.samples[key] = value
        else:
            if name.endswith('_bucket'):
                continue
            target.samples[''] = value
        # Histogram aggregates arrive as sibling series of the base name.
        if name.endswith('_sum') and not label_block:
            family(name[:-4]).sum = value
        elif name.endswith('_count') and not label_block:
            family(name[:-6]).count = value
    return families


def get(families: dict[str, MetricFamily], name: str) -> Optional[MetricFamily]:
    """Return one metric family, or ``None`` when it is absent."""
    return families.get(name)


def scalar(families: dict[str, MetricFamily], name: str) -> Optional[float]:
    """Return one unlabelled metric value, or ``None`` when unavailable."""
    family = families.get(name)
    return family.scalar() if family else None


def total(families: dict[str, MetricFamily], name: str, **labels: str) -> Optional[float]:
    """Return one labelled counter value, or ``None`` when unavailable."""
    family = families.get(name)
    return family.labelled(**labels) if family else None
