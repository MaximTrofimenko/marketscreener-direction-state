#!/usr/bin/env python3
"""Portable entry point: works from any directory without pip installation."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from marketscreener.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
