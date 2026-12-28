#!/usr/bin/env python3
# Author: clive
# Date: 28-Dec-2026
# Description: Checkout wrapper for the olmon.launcher_setup menu utility.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Run the menu launcher utility from a source checkout.

The installed ``launcher-setup`` console script provides the same behaviour
after ``pip install infer-insights``.
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from olmon.launcher_setup import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())