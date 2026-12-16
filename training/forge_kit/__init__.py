"""Isolated Model Forge tooling.

Reuses pure validation helpers from the backend package by adding ``backend``
to the import path. No training dependency is imported by the backend and no
backend dependency is imported here beyond dependency-free pure modules.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

__all__ = ["ROOT", "REPO_ROOT", "BACKEND_DIR"]
