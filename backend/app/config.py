from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
RUNS_DIR = Path(os.getenv("PROFBOARD_RUNS_DIR", BASE_DIR / "runs")).resolve()
DEFAULT_BASELINE = os.getenv("PROFBOARD_DEFAULT_BASELINE", "demo_base")
