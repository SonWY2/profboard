from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from backend.app.services.memray_profile_runner import run_memray_once
from backend.app.storage.run_store import RunStore


pytestmark = pytest.mark.skipif(shutil.which("memray") is None, reason="memray binary is not available")


def test_memray_smoke_runs_real_capture_stats_and_flamegraph(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)

    target = project_root / "smoke_target.py"
    target.write_text(
        "\n".join(
            [
                "data = [bytearray(256 * 1024) for _ in range(8)]",
                "print(len(data))",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    result = run_memray_once(
        store=store,
        command=[sys.executable, str(target)],
        project_root=project_root,
        cwd=project_root,
        run_id="memray_smoke",
        label="memray smoke",
        scenario="memray_smoke",
        target=str(target),
    )

    assert result["status"] == "created"
    assert result["returncode"] == 0
    assert result["stats_returncode"] == 0
    assert result["flamegraph_returncode"] == 0

    manifest = store.read_artifact_manifest("memray_smoke")
    assert manifest["profiler"] == "memray"
    assert manifest["raw_artifact_path"].endswith("/artifacts/memray/memray.stats.json")
    assert manifest["source_artifact_path"].endswith("/artifacts/memray/memray.stats.json")
    assert manifest["raw_metadata"]["runner"] == "memray_profile_runner"
    assert manifest["raw_metadata"]["command_args"][0] == sys.executable
    roles = {item["role"] for item in manifest["artifacts"]}
    assert {"profile_input", "capture", "flamegraph"}.issubset(roles)

    assert Path(result["capture_path"]).exists()
    assert Path(result["artifact_path"]).exists()
    assert Path(result["flamegraph_path"]).exists()
