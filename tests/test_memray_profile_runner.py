from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.app.services.memray_profile_runner import run_memray_once
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.storage.run_store import RunStore


def _write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_memray_runner_captures_stats_and_flamegraph_and_updates_manifest(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    cwd = project_root / "app"
    cwd.mkdir(parents=True, exist_ok=True)

    calls: list[list[str]] = []

    def fake_runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        calls.append(command_list)
        assert cwd == str(project_root / "app")
        assert capture_output is True
        assert text is True

        if command_list[:2] == ["memray", "run"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"memray capture")
        elif command_list[:2] == ["memray", "stats"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            _write_json(
                output_path,
                {
                    "metadata": {"peak_memory": 104857600},
                    "largest_allocations_by_size": [
                        {
                            "size": 52428800,
                            "count": 3,
                            "stack": [
                                {"function": "root", "filename": "app/main.py", "lineno": 1},
                                {"function": "allocate", "filename": "app/service.py", "lineno": 55},
                            ],
                        }
                    ],
                },
            )
        elif command_list[:2] == ["memray", "flamegraph"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text("<html></html>", encoding="utf-8")
        else:
            raise AssertionError(f"unexpected command: {command_list}")

        return subprocess.CompletedProcess(args=command_list, returncode=0, stdout="ok", stderr="")

    result = run_memray_once(
        store=store,
        command="python -m pytest -q tests/test_suite.py",
        project_root=project_root,
        cwd=Path("app"),
        run_id="memray_run",
        label="memray capture",
        scenario="memray_smoke",
        target="pytest -q tests/test_suite.py",
        command_runner=fake_runner,
    )

    assert result["status"] == "created"
    assert result["profiler"] == "memray"
    assert result["artifact_path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert result["capture_path"].endswith("runs/memray_run/artifacts/memray/memray.bin")
    assert result["flamegraph_path"].endswith("runs/memray_run/artifacts/memray/flamegraph.html")
    assert result["manifest_path"].endswith("runs/memray_run/artifacts/manifest.json")
    assert calls[0][:3] == ["memray", "run", "-o"]
    assert calls[1][:3] == ["memray", "stats", "--json"]
    assert calls[2][:2] == ["memray", "flamegraph"]

    manifest = store.read_artifact_manifest("memray_run")
    assert manifest["raw_artifact_path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert manifest["source_artifact_path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert any(item["role"] == "capture" and item["path"].endswith("runs/memray_run/artifacts/memray/memray.bin") for item in manifest["artifacts"])
    assert any(
        item["role"] == "flamegraph" and item["path"].endswith("runs/memray_run/artifacts/memray/flamegraph.html")
        for item in manifest["artifacts"]
    )
    assert manifest["raw_metadata"]["runner"] == "memray_profile_runner"
    assert manifest["raw_metadata"]["capture_path"].endswith("runs/memray_run/artifacts/memray/memray.bin")
    assert manifest["raw_metadata"]["stats_path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert manifest["raw_metadata"]["flamegraph_path"].endswith("runs/memray_run/artifacts/memray/flamegraph.html")
    assert manifest["raw_metadata"]["command"] == "python -m pytest -q tests/test_suite.py"
    assert manifest["raw_metadata"]["command_args"] == ["python", "-m", "pytest", "-q", "tests/test_suite.py"]
    assert manifest["raw_metadata"]["command_returncode"] == 0
    assert manifest["raw_metadata"]["stats_returncode"] == 0
    assert manifest["raw_metadata"]["flamegraph_returncode"] == 0

    meta = store.read_json("memray_run", "meta.json")
    assert "memray" in meta["tools_used"]
    assert "memray_profile_runner" in meta["tools_used"]


def test_memray_runner_can_skip_flamegraph(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)

    def fake_runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        if command_list[:2] == ["memray", "run"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"memray capture")
        elif command_list[:2] == ["memray", "stats"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            _write_json(output_path, {"largest_allocations_by_size": []})
        else:
            raise AssertionError(f"unexpected command: {command_list}")
        return subprocess.CompletedProcess(args=command_list, returncode=0, stdout="", stderr="")

    result = run_memray_once(
        store=store,
        command="python -m pytest -q tests/test_suite.py",
        project_root=project_root,
        run_id="memray_run_no_flamegraph",
        command_runner=fake_runner,
        generate_flamegraph=False,
    )

    assert result["status"] == "created"
    assert result["flamegraph_path"] is None
    manifest = store.read_artifact_manifest("memray_run_no_flamegraph")
    assert not any(item["role"] == "flamegraph" for item in manifest["artifacts"])


def test_memray_runner_returns_failed_status_when_commands_exit_nonzero(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)

    def fake_runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        if command_list[:2] == ["memray", "run"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"memray capture")
        elif command_list[:2] == ["memray", "stats"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            _write_json(
                output_path,
                {
                    "metadata": {"peak_memory": 104857600},
                    "largest_allocations_by_size": [
                        {
                            "size": 52428800,
                            "count": 3,
                            "stack": [
                                {"function": "root", "filename": "app/main.py", "lineno": 1},
                                {"function": "allocate", "filename": "app/service.py", "lineno": 55},
                            ],
                        }
                    ],
                },
            )
        elif command_list[:2] == ["memray", "flamegraph"]:
            output_path = Path(command_list[command_list.index("-o") + 1])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text("<html></html>", encoding="utf-8")
        else:
            raise AssertionError(f"unexpected command: {command_list}")

        return subprocess.CompletedProcess(args=command_list, returncode=3, stdout="warn", stderr="boom")

    result = run_memray_once(
        store=store,
        command="python -m pytest -q tests/test_suite.py",
        project_root=project_root,
        run_id="memray_failed_run",
        label="memray failed capture",
        scenario="memray_smoke",
        target="pytest -q tests/test_suite.py",
        command_runner=fake_runner,
    )

    assert result["status"] == "failed"
    assert result["returncode"] == 3
    assert result["stats_returncode"] == 3
    assert result["flamegraph_returncode"] == 3
    assert result["artifact_path"].endswith("runs/memray_failed_run/artifacts/memray/memray.stats.json")
    assert result["stdout"] == "warn"
    assert "memray run failed (3): boom" in result["stderr"]

    manifest = store.read_artifact_manifest("memray_failed_run")
    summary = store.read_json("memray_failed_run", "normalized/summary.json")
    assert manifest["raw_metadata"]["command_returncode"] == 3
    assert manifest["raw_metadata"]["stats_returncode"] == 3
    assert manifest["raw_metadata"]["flamegraph_returncode"] == 3
    assert any(item["role"] == "capture" for item in manifest["artifacts"])
    assert any(item["role"] == "profile_input" for item in manifest["artifacts"])
    assert summary["peak_alloc_mb"] == 100.0


def test_memray_runner_returns_failed_status_when_capture_fails(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)
    calls: list[list[str]] = []

    def fake_runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        calls.append(command_list)
        return subprocess.CompletedProcess(args=command_list, returncode=7, stdout="", stderr="capture failed")

    result = run_memray_once(
        store=store,
        command="python -m pytest -q tests/test_suite.py",
        project_root=project_root,
        run_id="memray_failed_capture",
        command_runner=fake_runner,
    )

    assert [call[:2] for call in calls] == [["memray", "run"]]
    assert result["status"] == "failed"
    assert result["returncode"] == 7
    assert result["stats_returncode"] == 1
    assert result["flamegraph_returncode"] == 1
    assert result["artifact_path"].endswith("runs/memray_failed_capture/artifacts/memray/memray.stats.json")

    stats_path = store.run_dir("memray_failed_capture") / "artifacts" / "memray" / "memray.stats.json"
    manifest = store.read_artifact_manifest("memray_failed_capture")
    summary = store.read_json("memray_failed_capture", "normalized/summary.json")
    assert stats_path.exists()
    assert manifest["raw_metadata"]["command_returncode"] == 7
    assert manifest["raw_metadata"]["stats_returncode"] == 1
    assert manifest["raw_metadata"]["flamegraph_returncode"] == 1
    assert any(item["role"] == "profile_input" for item in manifest["artifacts"])
    assert any(item["role"] == "capture" and item["size_bytes"] is None for item in manifest["artifacts"])
    assert summary["peak_alloc_mb"] == 0.0
    assert "memray run failed (7): capture failed" in result["stderr"]


def test_memray_runner_smoke_validates_real_memray_capture_and_stats(tmp_path):
    if shutil.which("memray") is None:
        pytest.skip("memray CLI is not installed")

    store = RunStore(runs_dir=tmp_path / "runs")
    project_root = tmp_path / "project"
    project_root.mkdir(parents=True, exist_ok=True)
    target_script = project_root / "alloc_target.py"
    target_script.write_text(
        "\n".join(
            [
                "def allocate():",
                "    chunks = []",
                "    for index in range(8):",
                "        chunks.append(bytearray((index + 1) * 1024))",
                "    return sum(len(chunk) for chunk in chunks)",
                "",
                "if __name__ == '__main__':",
                "    print(allocate())",
            ]
        ),
        encoding="utf-8",
    )

    result = run_memray_once(
        store=store,
        command=[str(target_script)],
        project_root=project_root,
        run_id="memray_real_smoke",
        label="memray real smoke",
        scenario="memray_smoke",
        target="alloc_target.py",
        generate_flamegraph=False,
    )

    assert result["status"] == "created"
    assert result["returncode"] == 0
    assert result["stats_returncode"] == 0
    assert result["flamegraph_returncode"] is None
    assert result["flamegraph_path"] is None
    assert result["flamegraph_command"] is None
    assert result["profiler"] == "memray"

    capture_path = Path(result["capture_path"])
    stats_path = Path(result["stats_path"])
    manifest_path = Path(result["manifest_path"])
    assert capture_path.exists()
    assert stats_path.exists()
    assert manifest_path.exists()
    assert capture_path.name == "memray.bin"
    assert stats_path.name == "memray.stats.json"

    summary = store.read_json("memray_real_smoke", "normalized/summary.json")
    samples = store.read_json("memray_real_smoke", "normalized/profile_samples.json")
    assert {"cpu_total_pct", "peak_alloc_mb", "p95_ms", "total_issues"}.issubset(summary)
    assert isinstance(samples, list)

    manifest = store.read_artifact_manifest("memray_real_smoke")
    assert manifest["profiler"] == "memray"
    assert manifest["raw_artifact_path"] == str(stats_path)
    assert manifest["source_artifact_path"] == str(stats_path)
    assert manifest["raw_metadata"]["runner"] == "memray_profile_runner"
    assert manifest["raw_metadata"]["stats_path"] == str(stats_path)
    assert manifest["raw_metadata"]["capture_path"] == str(capture_path)
    assert manifest["raw_metadata"]["flamegraph_path"] is None
    assert any(item["role"] == "profile_input" and item["path"] == str(stats_path) for item in manifest["artifacts"])
    assert any(item["role"] == "capture" and item["path"] == str(capture_path) for item in manifest["artifacts"])
    assert not any(item["role"] == "flamegraph" for item in manifest["artifacts"])

    meta = store.read_json("memray_real_smoke", "meta.json")
    assert meta["tools_used"] == ["memray", "memray_profile_runner"]
