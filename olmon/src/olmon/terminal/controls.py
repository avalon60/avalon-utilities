"""Terminal keyboard controls for the OLMON dashboard.

Letter shortcuts are case-insensitive and require a controlling terminal.
Non-interactive output never blocks on key input.
"""
from __future__ import annotations

import os
import select
import sys
import termios
import tty
from typing import IO, Optional

KEY_QUIT = 'q'
KEY_RESET = 'r'
KEY_LOCf = 'l'
KEY_LEGEND = 'h'


class KeyHandler:
    """Read single keystrokes from a terminal without blocking forever.

    When the input stream is not a terminal the handler reports that it is
    disabled and key reads return ``None`` immediately.
    """

    def __init__(self, stream: IO[str]) -> None:
        """Bind the handler to an input stream.

        Args:
            stream: The standard input stream to read from.
        """
        self._stream = stream
        self._enabled = sys.stdin.isatty()
        self._old: Optional[dict] = None

    @property
    def enabled(self) -> bool:
        """Whether key input is available from a controlling terminal."""
        return self._enabled

    def enter(self) -> None:
        """Put the terminal into cbreak mode, remembering prior settings."""
        if self._enabled:
            self._old = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())

    def exit(self) -> None:
        """Restore the prior terminal settings."""
        if self._old is not None:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._old)
            self._old = None

    def read_key(self, timeout: float) -> Optional[str]:
        """Read one key, waiting at most ``timeout`` seconds.

        Args:
            timeout: Maximum seconds to wait for input.

        Returns:
            The lower-cased key, or ``None`` when no key arrived.
        """
        if not self._enabled:
            return None
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            return os.read(sys.stdin.fileno(), 1).decode(errors='ignore').lower()
        return None
