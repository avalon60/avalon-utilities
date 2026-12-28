"""Bounded in-memory history management for OLMON telemetry samples.

The buffer holds a configurable number of samples and optionally enforces a
time-based retention ceiling, preventing unbounded growth. It is shared by the
terminal and web presentations; each presentation selects the window it needs.
"""
from __future__ import annotations

import collections
from typing import Iterator, Optional

from olmon.core.models import ThroughputSample

TERMINAL_VISIBLE_MAX = 60


class HistoryBuffer:
    """A bounded, ordered buffer of telemetry samples.

    Eviction is by sample count and, when configured, by age. Samples are
    mutable data objects so that the telemetry core can apply retrospective
    corrections (for example prefill reconstruction) in place.
    """

    def __init__(self, maxlen: int, retention_seconds: float | None = None) -> None:
        """Create a buffer bounded by count and optionally by age.

        Args:
            maxlen: Maximum number of samples retained.
            retention_seconds: Optional age ceiling in seconds.
        """
        self.capacity = max(1, int(maxlen))
        self._samples: collections.deque[ThroughputSample] = collections.deque(
            maxlen=self.capacity)
        self._retention = retention_seconds

    def append(self, sample: ThroughputSample) -> None:
        """Add a sample, evicting entries that exceed the age ceiling.

        Args:
            sample: The sample to retain.
        """
        self._samples.append(sample)
        if self._retention is not None:
            cutoff = sample.timestamp - self._retention
            while self._samples and self._samples[0].timestamp < cutoff:
                self._samples.popleft()

    def items(self) -> list[ThroughputSample]:
        """Return the retained samples, oldest first.

        Returns:
            A fresh list of the retained samples.
        """
        return list(self._samples)

    def tail(self, count: int) -> list[ThroughputSample]:
        """Return the most recent samples, oldest first.

        Args:
            count: The maximum number of samples to return.

        Returns:
            Up to ``count`` most recent samples.
        """
        items = list(self._samples)
        return items[-count:] if count < len(items) else items

    def __iter__(self) -> Iterator[ThroughputSample]:
        """Iterate over the retained samples, oldest first."""
        return iter(self._samples)

    def __len__(self) -> int:
        """Return the number of retained samples."""
        return len(self._samples)

    def find(self, timestamp: float) -> Optional[ThroughputSample]:
        """Locate a sample by timestamp.

        Args:
            timestamp: The sample timestamp.

        Returns:
            The matching sample, or ``None``.
        """
        for sample in self._samples:
            if sample.timestamp == timestamp:
                return sample
        return None

    def clear(self) -> None:
        """Remove all retained samples."""
        self._samples.clear()
