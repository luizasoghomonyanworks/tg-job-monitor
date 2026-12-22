#!/usr/bin/env python3
"""Keeps the old way of starting the tool working: `python monitor.py [--report]`."""

import sys
from pathlib import Path

from tg_job_monitor.__main__ import main

if __name__ == "__main__":
    command = "report" if "--report" in sys.argv[1:] else "run"
    sys.exit(main(["--config", str(Path(__file__).parent / "config.yaml"), command]))
