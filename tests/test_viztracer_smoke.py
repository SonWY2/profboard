from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.services.profile_sessions import ProfileSessionManager
from backend.app.storage.run_store import RunStore


pytestmark = pytest.mark.skipif(shutil.which("viztracer") is None, reason="viztracer binary is not available")


def test_viztracer_smoke_attach_runs_real_session(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    manager = ProfileSessionManager(store=store, ingest_service=ProfileIngestService(store=store))

    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)
    target_script = project_root / "viztracer_target.py"
    target_script.write_text(
        "\n".join(
            [
                "import time",
                "",
                "def hot_loop():",
                "    total = 0",
                "    for i in range(2000):",
                "        total += i * i",
                "    return total",
                "",
                "deadline = time.time() + 5",
                "while time.time() < deadline:",
                "    hot_loop()",
                "    time.sleep(0.05)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    target = subprocess.Popen(
        [sys.executable, "-u", str(target_script)],
        cwd=project_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        deadline = time.monotonic() + 5
        while target.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert target.poll() is None, "target process exited before viztracer attach could start"

        session = manager.start_attach(
            profiler="viztracer",
            pid=target.pid,
            run_id="viztracer_smoke",
            label="viztracer smoke",
            scenario="viztracer_smoke",
            duration_seconds=2,
            execute=True,
        )

        session_id = session["session_id"]
        completed = _wait_for_session(manager, session_id)

        assert completed["status"] == "completed"
        assert completed["profiler"] == "viztracer"
        assert completed["artifact_path"].endswith("/artifacts/viztracer/trace.json")

        manifest = store.read_artifact_manifest("viztracer_smoke")
        assert manifest["profiler"] == "viztracer"
        assert manifest["raw_artifact_path"].endswith("/artifacts/viztracer/trace.json")
        assert manifest["source_artifact_path"].endswith("/artifacts/viztracer/trace.json")
        assert manifest["raw_metadata"]["runner"] == "viztracer"
        assert Path(completed["artifact_path"]).exists()
        assert store.read_json("viztracer_smoke", f"sessions/{session_id}.json")["status"] == "completed"
    finally:
        if target.poll() is None:
            target.terminate()
            try:
                target.wait(timeout=5)
            except subprocess.TimeoutExpired:
                target.kill()
                target.wait(timeout=5)


def _wait_for_session(manager: ProfileSessionManager, session_id: str) -> dict[str, object]:
    deadline = time.monotonic() + 30
    last_seen: dict[str, object] | None = None
    while time.monotonic() < deadline:
        session = manager.get(session_id)
        if session is not None:
            last_seen = session
            if session.get("status") in {"completed", "failed", "stopped"}:
                return session
        time.sleep(0.1)
    raise AssertionError(f"session did not complete: {last_seen}")
