from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.services.demo_data import build_demo_runs
from backend.app.storage.run_store import RunStore


def main() -> None:
    store = RunStore()
    created = build_demo_runs(store, overwrite=True)
    print({"created": created})


if __name__ == "__main__":
    main()
