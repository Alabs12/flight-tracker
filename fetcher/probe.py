"""Live check of every source: `python probe.py`. Same as `python -m flight_tracker probe`."""

import sys

from flight_tracker.cli import main

raise SystemExit(main(["probe", *sys.argv[1:]]))
