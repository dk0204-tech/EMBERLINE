#!/usr/bin/env python3
"""Evaluation Lab CLI entry point for a completed run record."""

from __future__ import annotations

import sys
from pathlib import Path

TRAINING_ROOT = Path(__file__).resolve().parents[1]
if str(TRAINING_ROOT) not in sys.path:
    sys.path.insert(0, str(TRAINING_ROOT))

from forge import main  # noqa: E402


if __name__ == "__main__":
    argv = ["evaluate-run", *sys.argv[1:]]
    raise SystemExit(main(argv))
