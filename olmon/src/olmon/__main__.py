"""Allow running OLMON as ``python -m olmon``."""
from olmon.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
