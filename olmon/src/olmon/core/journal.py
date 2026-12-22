"""Follow new Ollama service journal messages.

The follower streams JSON records from ``journalctl`` into a bounded queue so
that the display loop never blocks on journal I/O. It is read-only and never
mutates the service.
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
from typing import Any, Optional


class Journal:
    """Follow new service journal messages in a bounded background queue."""

    def __init__(self) -> None:
        """Start the journal follower if possible, degrading gracefully otherwise."""
        self.events: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=4096)
        self.process: Optional[subprocess.Popen[str]] = None
        self.status = 'unavailable'
        try:
            self.process = subprocess.Popen(
                ['journalctl', '-u', 'ollama', '-n', '0', '-f', '-o', 'json', '--no-pager'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            self.status = 'following'
            threading.Thread(target=self._reader, daemon=True).start()
        except OSError:
            pass

    def _reader(self) -> None:
        """Read journal records without blocking the display loop."""
        assert self.process and self.process.stdout
        for line in self.process.stdout:
            try:
                entry = json.loads(line)
                if isinstance(entry, dict):
                    self.events.put_nowait(entry)
            except (ValueError, queue.Full):
                if self.events.full():
                    self.status = 'overflow; events lost'
        if self.status == 'following':
            self.status = 'stopped or permission denied'

    def drain(self) -> list[dict[str, Any]]:
        """Collect all currently queued journal records.

        Returns:
            The queued records, oldest first.
        """
        records: list[dict[str, Any]] = []
        while True:
            try:
                records.append(self.events.get_nowait())
            except queue.Empty:
                return records

    def close(self) -> None:
        """Stop and reap the journal follower."""
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            if self.process.stdout:
                self.process.stdout.close()
