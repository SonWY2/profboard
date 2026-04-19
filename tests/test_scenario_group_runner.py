from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers import scenario_groups as scenario_groups_router
from backend.app.services import memray_profile_runner
from backend.app.services import pytest_profile_runner
from backend.app.services import scenario_group_runner
from backend.app.storage.run_store import RunStore


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    monkeypatch.setattr(scenario_groups_router, "store", store)
    return TestClient(app), store


def _write_scenario_spec(
    tmp_path,
    *,
    scenario_id: str = "search_api",
    spec_type: str = "http_replay",
    repeats: int = 3,
    warmup: int = 0,
    command_run: str | None = None,
    include_http: bool = True,
) -> str:
    spec_path = tmp_path / f"{scenario_id}.yml"
    lines = [
        "version: 1",
        f"id: {scenario_id}",
        f"type: {spec_type}",
        "project:",
        "  name: sample-service",
        "  root: /abs/sample-service",
    ]
    if command_run is not None:
        lines.extend(
            [
                "command:",
                f"  run: {command_run}",
            ]
        )
    if include_http:
        lines.extend(
            [
                "run:",
                f"  repeats: {repeats}",
                f"  warmup: {warmup}",
                "  timeout_seconds: 5",
                "aggregate:",
                "  strategy: median",
                "http:",
                "  base_url: http://example.test",
                "server:",
                "  mode: external",
                "requests:",
                "  - name: search",
                "    method: GET",
                "    path: /v1/search",
            ]
        )
    spec_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(spec_path)


def _write_pytest_profile_spec(
    tmp_path,
    *,
    scenario_id: str = "pytest_profile_api",
    repeats: int = 2,
    warmup: int = 1,
    command_run: str = "/abs/sample-service/.venv/bin/python -m pytest -q",
    profiler_name: str = "py-spy",
    output_format: str = "speedscope",
    project_root: str = "/abs/sample-service",
    command_cwd: str | None = None,
) -> str:
    cwd = command_cwd or project_root
    spec_path = tmp_path / f"{scenario_id}.yml"
    spec_path.write_text(
        "\n".join(
            [
                "version: 1",
                f"id: {scenario_id}",
                "type: pytest_profile",
                "project:",
                "  name: sample-service",
                f"  root: {project_root}",
                "command:",
                f"  run: {command_run}",
                f"  cwd: {cwd}",
                "profiler:",
                f"  name: {profiler_name}",
                f"  output_format: {output_format}",
                "run:",
                f"  repeats: {repeats}",
                f"  warmup: {warmup}",
                "  timeout_seconds: 5",
                "aggregate:",
                "  strategy: median",
                "baseline:",
                "  select: latest_successful_same_scenario",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return str(spec_path)


def _fake_executor(durations: list[float]):
    def executor(base_url: str, step, timeout_seconds: int):
        duration_ms = durations.pop(0)
        return {
            "url": f"{base_url.rstrip('/')}/{step.path.lstrip('/')}",
            "status_code": 200,
            "duration_ms": duration_ms,
            "response_headers": {"content-type": "application/json"},
            "response_body": "{\"ok\": true}",
            "error": None,
        }

    return executor


def _fake_profile_runner(returncode: int = 0):
    payload = {
        "shared": {
            "frames": [
                {"name": "root", "file": "tests/test_suite.py", "line": 1},
                {"name": "hot_path", "file": "tests/test_suite.py", "line": 10},
            ]
        },
        "profiles": [
            {
                "type": "sampled",
                "unit": "samples",
                "samples": [[0, 1], [0, 1]],
                "weights": [1, 3],
            }
        ],
    }

    def runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        output_path = None
        for flag in ("-o", "--output"):
            if flag in command_list:
                output_path = Path(command_list[command_list.index(flag) + 1])
                break
        assert output_path is not None, f"missing output path in command: {command_list}"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload), encoding="utf-8")
        return subprocess.CompletedProcess(args=command_list, returncode=returncode, stdout="profile ok", stderr="")

    return runner


def _fake_memray_runner(returncode: int = 0):
    def runner(command, cwd=None, env=None, capture_output=None, text=None):
        command_list = list(command)
        output_path = None
        for flag in ("-o", "--output"):
            if flag in command_list:
                output_path = Path(command_list[command_list.index(flag) + 1])
                break
        assert output_path is not None, f"missing output path in command: {command_list}"
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if command_list[:2] == ["memray", "run"]:
            output_path.write_bytes(b"memray capture")
        elif command_list[:2] == ["memray", "stats"]:
            output_path.write_text(
                json.dumps(
                    {
                        "metadata": {"peak_memory": 104857600},
                        "largest_allocations_by_size": [
                            {
                                "size": 52428800,
                                "count": 3,
                                "stack": [
                                    {"function": "root", "filename": "tests/test_suite.py", "lineno": 1},
                                    {"function": "hot_path", "filename": "tests/test_suite.py", "lineno": 10},
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
        elif command_list[:2] == ["memray", "flamegraph"]:
            output_path.write_text("<html></html>", encoding="utf-8")
        else:
            raise AssertionError(f"unexpected command: {command_list}")

        return subprocess.CompletedProcess(args=command_list, returncode=returncode, stdout="memray ok", stderr="")

    return runner


def _fake_memray_profile_runner():
    payloads = [
        {
            "summary": {"cpu_total_pct": 0.0, "peak_alloc_mb": 12.0, "p95_ms": 0.0, "total_issues": 0},
            "symbol_metrics": [
                {
                    "symbol_id": "memray::allocate",
                    "name": "allocate",
                    "qualname": "tests/test_suite.py::allocate:10",
                    "file_path": "tests/test_suite.py",
                    "kind": "function",
                    "cpu_pct": 0.0,
                    "wall_ms": 0.0,
                    "alloc_mb": 12.0,
                    "invocations": 3,
                    "hot_score": 40.0,
                }
            ],
            "profile_samples": [
                {
                    "profile_kind": "alloc",
                    "stack": ["root", "allocate"],
                    "value": 12.0,
                    "unit": "mb",
                    "route": None,
                }
            ],
            "alloc_mb": 12.0,
            "invocations": 3,
            "hot_score": 40.0,
        },
        {
            "summary": {"cpu_total_pct": 0.0, "peak_alloc_mb": 18.0, "p95_ms": 0.0, "total_issues": 0},
            "symbol_metrics": [
                {
                    "symbol_id": "memray::allocate",
                    "name": "allocate",
                    "qualname": "tests/test_suite.py::allocate:10",
                    "file_path": "tests/test_suite.py",
                    "kind": "function",
                    "cpu_pct": 0.0,
                    "wall_ms": 0.0,
                    "alloc_mb": 18.0,
                    "invocations": 5,
                    "hot_score": 50.0,
                }
            ],
            "profile_samples": [
                {
                    "profile_kind": "alloc",
                    "stack": ["root", "allocate"],
                    "value": 18.0,
                    "unit": "mb",
                    "route": None,
                }
            ],
            "alloc_mb": 18.0,
            "invocations": 5,
            "hot_score": 50.0,
        },
    ]
    calls: list[dict[str, object]] = []

    def runner(
        *,
        store,
        command,
        project_root,
        cwd=None,
        run_id=None,
        label=None,
        scenario=None,
        target=None,
        route=None,
        method=None,
        generate_flamegraph=True,
        native=False,
        follow_fork=False,
        trace_python_allocators=False,
        ingest_service=None,
        command_runner=None,
        env=None,
    ):
        assert command == "/abs/sample-service/.venv/bin/python -m pytest -q"
        calls.append(
            {
                "run_id": run_id,
                "command": command,
                "project_root": str(project_root),
                "cwd": str(cwd),
                "generate_flamegraph": generate_flamegraph,
                "scenario": scenario,
                "target": target,
                "label": label,
            }
        )
        assert payloads, "unexpected extra memray child run"
        payload = payloads.pop(0)

        artifact_root = store.run_dir(run_id)
        memray_dir = artifact_root / "artifacts" / "memray"
        memray_dir.mkdir(parents=True, exist_ok=True)
        capture_path = memray_dir / "memray.bin"
        stats_path = memray_dir / "memray.stats.json"
        flamegraph_path = memray_dir / "flamegraph.html"
        capture_path.write_bytes(b"memray capture")
        stats_path.write_text(
            json.dumps(
                {
                    "metadata": {"peak_memory": int(payload["alloc_mb"] * 1024 * 1024)},
                    "largest_allocations_by_size": [
                        {
                            "size": int(payload["alloc_mb"] * 1024 * 1024),
                            "count": payload["invocations"],
                            "stack": [
                                {"function": "root", "filename": "tests/test_suite.py", "lineno": 1},
                                {"function": "allocate", "filename": "tests/test_suite.py", "lineno": 10},
                            ],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        flamegraph_path.write_text("<html><body>memray</body></html>", encoding="utf-8")

        summary = payload["summary"]
        symbol_metrics = payload["symbol_metrics"]
        profile_samples = payload["profile_samples"]
        store.write_run(
            run_id,
            meta={
                "run_id": run_id,
                "label": label,
                "created_at": "2026-04-18T10:30:00",
                "scenario": scenario,
                "scenario_id": scenario,
                "scenario_type": "pytest_profile",
                "scenario_path": "/abs/sample-service/.profboard/scenarios/pytest_profile.yml",
                "target": target,
                "git_sha": None,
                "baseline_of": None,
                "repo_root": "/abs/sample-service",
                "tools_used": ["memray", "memray_profile_runner"],
            },
            summary=summary,
            symbols=[
                {
                    "symbol_id": "memray::allocate",
                    "name": "allocate",
                    "qualname": "tests/test_suite.py::allocate:10",
                    "file_path": "tests/test_suite.py",
                    "kind": "function",
                    "start_line": 10,
                    "end_line": 10,
                    "tags": ["memray", "alloc"],
                }
            ],
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=[
                {
                    "file_path": "tests/test_suite.py",
                    "line_no": 10,
                    "cpu_pct": 0.0,
                    "wall_ms": 0.0,
                    "alloc_mb": payload["alloc_mb"],
                    "leak_score": round(payload["alloc_mb"] / 18.0, 4),
                }
            ],
            route_metrics=[],
            profile_samples=profile_samples,
            issues=[],
        )
        store.write_artifact_manifest(
            run_id,
            {
                "manifest_version": 1,
                "profiler": "memray",
                "raw_artifact_path": str(stats_path),
                "source_artifact_path": str(stats_path),
                "raw_metadata": {
                    "runner": "memray_profile_runner",
                    "capture_path": str(capture_path),
                    "stats_path": str(stats_path),
                    "flamegraph_path": str(flamegraph_path),
                    "record_count": 1,
                },
                "artifacts": [
                    {
                        "path": str(stats_path),
                        "kind": "raw",
                        "profiler": "memray",
                        "role": "profile_input",
                        "content_type": "application/json",
                        "size_bytes": stats_path.stat().st_size,
                    },
                    {
                        "path": str(capture_path),
                        "kind": "raw",
                        "profiler": "memray",
                        "role": "capture",
                        "content_type": "application/octet-stream",
                        "size_bytes": capture_path.stat().st_size,
                    },
                    {
                        "path": str(flamegraph_path),
                        "kind": "derived",
                        "profiler": "memray",
                        "role": "flamegraph",
                        "content_type": "text/html",
                        "size_bytes": flamegraph_path.stat().st_size,
                    },
                ],
                "generated_at": "2026-04-18T10:30:00",
                "normalized_files": store.list_existing_normalized_files(run_id),
            },
        )
        return {
            "run_id": run_id,
            "status": "created",
            "profiler": "memray",
            "artifact_path": str(stats_path),
            "capture_path": str(capture_path),
            "stats_path": str(stats_path),
            "flamegraph_path": str(flamegraph_path),
            "manifest_path": str(store.run_dir(run_id) / "artifacts" / "manifest.json"),
            "stdout": "memray ok",
            "stderr": "",
        }

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


def _seed_aggregate_run(
    store: RunStore,
    run_id: str,
    *,
    created_at: str,
    scenario_id: str,
    target: str,
) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": created_at,
            "scenario": scenario_id,
            "scenario_id": scenario_id,
            "scenario_type": "http_replay",
            "scenario_path": "/abs/sample-service/.profboard/scenarios/baseline.yml",
            "target": target,
            "baseline_of": None,
            "repo_root": "/abs/sample-service",
            "group_id": "search_api_20260418_000000_abcd",
            "run_role": "aggregate",
            "run_status": "success",
            "aggregate_of": ["search_api_20260418_000000_abcd_001"],
            "representative_run_id": "search_api_20260418_000000_abcd_001",
            "outlier_run_ids": [],
            "stability": "stable",
            "tools_used": ["scenario_group_runner"],
        },
        summary={"cpu_total_pct": 88.0, "peak_alloc_mb": 120.0, "p95_ms": 80.0, "total_issues": 0},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=[
            {
                "route": "/v1/search",
                "method": "GET",
                "request_count": 1,
                "p50_ms": 80.0,
                "p95_ms": 80.0,
                "p99_ms": 80.0,
                "max_ms": 80.0,
                "cpu_pct": 55.0,
                "wall_ms": 80.0,
                "alloc_mb": 12.0,
                "sample_count": 1,
                "error_count": 0,
                "issue_count": 0,
                "hot_score": 56.75,
                "source_profiler": "scenario_group_runner",
                "scenario": scenario_id,
            }
        ],
        profile_samples=[],
        issues=[],
    )


def test_scenario_group_run_creates_child_runs_and_aggregate_artifacts(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_scenario_spec(tmp_path, repeats=3, warmup=0)
    durations = [12.0, 12.0, 12.0]
    monkeypatch.setattr(scenario_group_runner, "execute_http_request", _fake_executor(durations))

    response = client.post(
        "/scenario-groups/run",
        json={"scenario_path": scenario_path},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["scenario_id"] == "search_api"
    assert body["scenario_type"] == "http_replay"
    assert body["child_run_count"] == 3
    assert body["baseline_run_id"] is None
    assert body["regression_count"] == 0
    assert body["stability"] == "stable"
    assert len(body["artifact_paths"]) == 2
    assert body["artifact_paths"][0].endswith("/artifacts/scenario_group.json")
    assert body["artifact_paths"][1].endswith("/artifacts/manifest.json")

    aggregate_run_id = body["aggregate_run_id"]
    aggregate_meta = store.read_json(aggregate_run_id, "meta.json")
    assert aggregate_meta["run_role"] == "aggregate"
    assert aggregate_meta["group_id"] == body["group_id"]
    assert aggregate_meta["aggregate_of"] == store.read_json(aggregate_run_id, "artifacts/scenario_group.json")["child_run_ids"]
    assert aggregate_meta["representative_run_id"] == body["representative_run_id"]
    assert aggregate_meta["stability"] == "stable"
    assert aggregate_meta["scenario_id"] == "search_api"
    assert aggregate_meta["scenario_type"] == "http_replay"
    assert aggregate_meta["scenario_path"] == scenario_path

    group_payload = store.read_json(aggregate_run_id, "artifacts/scenario_group.json")
    assert group_payload["group_id"] == body["group_id"]
    assert group_payload["scenario_id"] == "search_api"
    assert group_payload["scenario_type"] == "http_replay"
    assert group_payload["repeat_count"] == 3
    assert group_payload["warmup_count"] == 0
    assert group_payload["baseline_run_id"] is None
    assert len(group_payload["child_run_ids"]) == 3

    manifest = store.read_json(aggregate_run_id, "artifacts/manifest.json")
    assert manifest["profiler"] == "scenario_group_runner"
    assert manifest["raw_artifact_path"].endswith("/artifacts/scenario_group.json")
    assert manifest["raw_metadata"]["group_id"] == body["group_id"]
    assert manifest["raw_metadata"]["scenario_id"] == "search_api"
    assert manifest["raw_metadata"]["repeat_count"] == 3
    assert manifest["raw_metadata"]["warmup_count"] == 0
    assert manifest["raw_metadata"]["aggregate_strategy"] == "median"
    assert manifest["raw_metadata"]["stability"] == "stable"
    assert "normalized/summary.json" in manifest["normalized_files"]
    assert "normalized/route_metrics.json" in manifest["normalized_files"]
    assert "normalized/issues.json" in manifest["normalized_files"]

    child_run_id = aggregate_meta["aggregate_of"][0]
    child_meta = store.read_json(child_run_id, "meta.json")
    assert child_meta["run_role"] == "child"
    assert child_meta["group_id"] == body["group_id"]


def test_scenario_group_run_uses_latest_successful_aggregate_baseline(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_scenario_spec(tmp_path, scenario_id="search_api", repeats=2, warmup=0)
    _seed_aggregate_run(
        store,
        "search_api_aggregate_20260418_000000_abcd",
        created_at="2026-04-18T00:00:00+00:00",
        scenario_id="search_api",
        target="sample-service",
    )
    monkeypatch.setattr(scenario_group_runner, "execute_http_request", _fake_executor([11.0, 11.0]))

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    body = response.json()
    assert body["baseline_run_id"] == "search_api_aggregate_20260418_000000_abcd"
    assert body["baseline_selection"]["selected"] is True
    assert body["baseline_selection"]["baseline_selection"] == "auto"


def test_scenario_group_get_returns_group_payload(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_scenario_spec(tmp_path, scenario_id="group_api", repeats=2, warmup=0)
    monkeypatch.setattr(scenario_group_runner, "execute_http_request", _fake_executor([9.0, 9.0]))

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    group_id = response.json()["group_id"]

    fetch = client.get(f"/scenario-groups/{group_id}")
    assert fetch.status_code == 200
    payload = fetch.json()
    assert payload["group_id"] == group_id
    assert payload["scenario_id"] == "group_api"
    assert payload["aggregate_run_id"] == response.json()["aggregate_run_id"]


def test_scenario_group_run_supports_pytest_profile_and_writes_symbol_metrics(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_pytest_profile_spec(tmp_path, scenario_id="pytest_profile_api", repeats=2, warmup=1)
    monkeypatch.setattr(pytest_profile_runner.subprocess, "run", _fake_profile_runner())

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    body = response.json()
    assert body["scenario_type"] == "pytest_profile"
    assert body["child_run_count"] == 2
    assert body["stability"] == "stable"
    assert body["regression_count"] == 0

    aggregate_run_id = body["aggregate_run_id"]
    aggregate_meta = store.read_json(aggregate_run_id, "meta.json")
    assert aggregate_meta["run_role"] == "aggregate"
    assert aggregate_meta["scenario_type"] == "pytest_profile"
    assert aggregate_meta["run_status"] == "success"
    assert aggregate_meta["baseline_of"] is None

    aggregate_symbol_metrics = store.read_json(aggregate_run_id, "normalized/symbol_metrics.json")
    assert len(aggregate_symbol_metrics) == 1
    assert aggregate_symbol_metrics[0]["hot_score"] == 100.0

    group_payload = store.read_json(aggregate_run_id, "artifacts/scenario_group.json")
    assert group_payload["child_run_statuses"] == ["success", "success"]
    assert group_payload["aggregate_symbol_metrics"][0]["hot_score"] == 100.0


def test_scenario_group_run_supports_memray_and_writes_symbol_metrics(api_client, tmp_path, monkeypatch):
    client, store = api_client
    project_root = tmp_path / "sample-service"
    project_root.mkdir(parents=True, exist_ok=True)
    scenario_path = _write_pytest_profile_spec(
        tmp_path,
        scenario_id="memray_profile_api",
        repeats=2,
        warmup=1,
        profiler_name="memray",
        command_run="python -m pytest -q",
        project_root=str(project_root),
        command_cwd=str(project_root),
    )
    monkeypatch.setattr(memray_profile_runner.subprocess, "run", _fake_memray_runner())

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    body = response.json()
    assert body["scenario_type"] == "pytest_profile"
    assert body["child_run_count"] == 2
    assert body["stability"] == "stable"
    assert body["regression_count"] == 0

    aggregate_run_id = body["aggregate_run_id"]
    aggregate_meta = store.read_json(aggregate_run_id, "meta.json")
    assert aggregate_meta["run_role"] == "aggregate"
    assert aggregate_meta["scenario_type"] == "pytest_profile"
    assert aggregate_meta["run_status"] == "success"
    assert aggregate_meta["baseline_of"] is None

    aggregate_symbol_metrics = store.read_json(aggregate_run_id, "normalized/symbol_metrics.json")
    assert len(aggregate_symbol_metrics) == 1
    assert aggregate_symbol_metrics[0]["hot_score"] == 50.0
    assert aggregate_symbol_metrics[0]["alloc_mb"] == 50.0

    child_run_id = body["child_run_ids"][0]
    manifest = store.read_artifact_manifest(child_run_id)
    assert manifest["profiler"] == "memray"
    assert manifest["raw_artifact_path"].endswith("/artifacts/memray/memray.stats.json")
    assert manifest["source_artifact_path"].endswith("/artifacts/memray/memray.stats.json")
    assert manifest["raw_metadata"]["runner"] == "memray_profile_runner"
    assert any(item["role"] == "capture" for item in manifest["artifacts"])
    assert any(item["role"] == "profile_input" for item in manifest["artifacts"])
    assert any(item["role"] == "flamegraph" for item in manifest["artifacts"])

    group_payload = store.read_json(aggregate_run_id, "artifacts/scenario_group.json")
    assert group_payload["child_run_statuses"] == ["success", "success"]
    assert group_payload["aggregate_symbol_metrics"][0]["hot_score"] == 50.0
    assert group_payload["aggregate_summary"]["peak_alloc_mb"] == 100.0


def test_scenario_group_run_records_failed_memray_child_without_aborting(api_client, tmp_path, monkeypatch):
    client, store = api_client
    project_root = tmp_path / "sample-service"
    project_root.mkdir(parents=True, exist_ok=True)
    scenario_path = _write_pytest_profile_spec(
        tmp_path,
        scenario_id="memray_partial_failure_api",
        repeats=2,
        warmup=0,
        profiler_name="memray",
        command_run="python -m pytest -q",
        project_root=str(project_root),
        command_cwd=str(project_root),
    )
    calls: list[dict[str, object]] = []

    def fake_run_memray_once(
        *,
        store,
        command,
        project_root,
        cwd=None,
        run_id=None,
        label=None,
        scenario=None,
        target=None,
        route=None,
        method=None,
        generate_flamegraph=True,
        native=False,
        follow_fork=False,
        trace_python_allocators=False,
        ingest_service=None,
        command_runner=None,
        env=None,
    ):
        calls.append({"run_id": run_id, "generate_flamegraph": generate_flamegraph})
        if str(run_id).endswith("_001"):
            raise RuntimeError("memray run failed (7): capture failed")

        artifact_root = store.run_dir(run_id)
        memray_dir = artifact_root / "artifacts" / "memray"
        memray_dir.mkdir(parents=True, exist_ok=True)
        capture_path = memray_dir / "memray.bin"
        stats_path = memray_dir / "memray.stats.json"
        capture_path.write_bytes(b"memray capture")
        stats_path.write_text(json.dumps({"largest_allocations_by_size": []}), encoding="utf-8")
        store.write_run(
            run_id,
            meta={
                "run_id": run_id,
                "label": label,
                "created_at": "2026-04-18T10:30:00",
                "scenario": scenario,
                "scenario_id": scenario,
                "scenario_type": "pytest_profile",
                "scenario_path": scenario_path,
                "target": target,
                "git_sha": None,
                "baseline_of": None,
                "repo_root": str(project_root),
                "tools_used": ["memray", "memray_profile_runner"],
            },
            summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 24.0, "p95_ms": 0.0, "total_issues": 0},
            symbols=[
                {
                    "symbol_id": "memray::allocate",
                    "name": "allocate",
                    "qualname": "tests/test_suite.py::allocate:10",
                    "file_path": "tests/test_suite.py",
                    "kind": "function",
                    "start_line": 10,
                    "end_line": 10,
                    "tags": ["memray", "alloc"],
                }
            ],
            edges=[],
            symbol_metrics=[
                {
                    "symbol_id": "memray::allocate",
                    "name": "allocate",
                    "qualname": "tests/test_suite.py::allocate:10",
                    "file_path": "tests/test_suite.py",
                    "kind": "function",
                    "cpu_pct": 0.0,
                    "wall_ms": 0.0,
                    "alloc_mb": 24.0,
                    "invocations": 4,
                    "hot_score": 44.0,
                }
            ],
            line_metrics=[],
            route_metrics=[],
            profile_samples=[],
            issues=[],
        )
        store.write_artifact_manifest(
            run_id,
            {
                "manifest_version": 1,
                "profiler": "memray",
                "raw_artifact_path": str(stats_path),
                "source_artifact_path": str(stats_path),
                "raw_metadata": {"runner": "memray_profile_runner", "capture_path": str(capture_path)},
                "artifacts": [
                    {
                        "path": str(stats_path),
                        "kind": "raw",
                        "profiler": "memray",
                        "role": "profile_input",
                        "content_type": "application/json",
                        "size_bytes": stats_path.stat().st_size,
                    },
                    {
                        "path": str(capture_path),
                        "kind": "raw",
                        "profiler": "memray",
                        "role": "capture",
                        "content_type": "application/octet-stream",
                        "size_bytes": capture_path.stat().st_size,
                    },
                ],
                "generated_at": "2026-04-18T10:30:00",
                "normalized_files": store.list_existing_normalized_files(run_id),
            },
        )
        return {
            "run_id": run_id,
            "status": "created",
            "profiler": "memray",
            "artifact_path": str(stats_path),
            "capture_path": str(capture_path),
            "stats_path": str(stats_path),
            "flamegraph_path": None,
            "manifest_path": str(store.run_dir(run_id) / "artifacts" / "manifest.json"),
        }

    monkeypatch.setattr(scenario_group_runner, "run_memray_once", fake_run_memray_once)

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    body = response.json()
    assert body["scenario_type"] == "pytest_profile"
    assert body["child_run_count"] == 2
    assert body["stability"] == "failed"

    aggregate_meta = store.read_json(body["aggregate_run_id"], "meta.json")
    assert aggregate_meta["run_status"] == "failed"
    assert aggregate_meta["aggregate_of"] == body["child_run_ids"]

    group_payload = store.read_json(body["aggregate_run_id"], "artifacts/scenario_group.json")
    assert group_payload["child_run_statuses"] == ["failed", "success"]
    assert group_payload["child_run_ids"] == body["child_run_ids"]
    assert group_payload["aggregate_summary"]["peak_alloc_mb"] == 24.0

    failed_child_meta = store.read_json(body["child_run_ids"][0], "meta.json")
    assert failed_child_meta["run_status"] == "failed"
    assert "memray_profile_runner" in failed_child_meta["tools_used"]
    assert calls == [
        {"run_id": body["child_run_ids"][0], "generate_flamegraph": True},
        {"run_id": body["child_run_ids"][1], "generate_flamegraph": True},
    ]


def test_scenario_group_aggregate_recomputes_from_child_runs(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_scenario_spec(tmp_path, scenario_id="reagg_api", repeats=2, warmup=0)
    monkeypatch.setattr(scenario_group_runner, "execute_http_request", _fake_executor([10.0, 10.0]))

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})
    assert response.status_code == 200
    body = response.json()
    aggregate_run_id = body["aggregate_run_id"]
    child_run_id = body["child_run_ids"][0]

    route_metrics = store.read_json(child_run_id, "normalized/route_metrics.json")
    route_metrics[0]["p95_ms"] = 40.0
    route_metrics[0]["p50_ms"] = 40.0
    route_metrics[0]["p99_ms"] = 40.0
    route_metrics[0]["max_ms"] = 40.0
    route_metrics[0]["wall_ms"] = 40.0
    store.write_json(child_run_id, "normalized/route_metrics.json", route_metrics)

    aggregate = client.post(f"/scenario-groups/{body['group_id']}/aggregate")
    assert aggregate.status_code == 200
    aggregate_body = aggregate.json()
    assert aggregate_body["status"] == "updated"
    assert aggregate_body["aggregate_run_id"] == aggregate_run_id

    aggregate_route_metrics = store.read_json(aggregate_run_id, "normalized/route_metrics.json")
    assert aggregate_route_metrics[0]["p95_ms"] == 25.0
    aggregate_summary = store.read_json(aggregate_run_id, "normalized/summary.json")
    assert aggregate_summary["p95_ms"] == 25.0


def test_scenario_group_aggregate_recomputes_pytest_profile_child_runs(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_pytest_profile_spec(tmp_path, scenario_id="pytest_reagg_api", repeats=2, warmup=0)
    monkeypatch.setattr(pytest_profile_runner.subprocess, "run", _fake_profile_runner())

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})
    assert response.status_code == 200
    body = response.json()
    aggregate_run_id = body["aggregate_run_id"]
    group_id = body["group_id"]
    child_run_id = body["child_run_ids"][0]

    symbol_metrics = store.read_json(child_run_id, "normalized/symbol_metrics.json")
    symbol_metrics[0]["hot_score"] = 10.0
    store.write_json(child_run_id, "normalized/symbol_metrics.json", symbol_metrics)

    aggregate = client.post(f"/scenario-groups/{group_id}/aggregate")
    assert aggregate.status_code == 200
    aggregate_body = aggregate.json()
    assert aggregate_body["status"] == "updated"
    assert aggregate_body["aggregate_run_id"] == aggregate_run_id
    assert aggregate_body["stability"] == "noisy"

    aggregate_symbol_metrics = store.read_json(aggregate_run_id, "normalized/symbol_metrics.json")
    assert aggregate_symbol_metrics[0]["hot_score"] == 55.0


def test_scenario_group_run_does_not_require_a_prior_aggregate_baseline(api_client, tmp_path, monkeypatch):
    client, store = api_client
    scenario_path = _write_scenario_spec(tmp_path, scenario_id="health_api", repeats=2, warmup=0)
    monkeypatch.setattr(scenario_group_runner, "execute_http_request", _fake_executor([10.0, 10.0]))

    response = client.post("/scenario-groups/run", json={"scenario_path": scenario_path})

    assert response.status_code == 200
    body = response.json()
    assert body["baseline_run_id"] is None

    aggregate_meta = store.read_json(body["aggregate_run_id"], "meta.json")
    assert aggregate_meta["baseline_of"] is None
    assert aggregate_meta["run_role"] == "aggregate"


def test_scenario_group_run_rejects_invalid_scenario_path(api_client):
    client, _store = api_client

    response = client.post(
        "/scenario-groups/run",
        json={"scenario_path": "relative/path.yml"},
    )

    assert response.status_code == 400
    assert "absolute path" in response.json()["detail"]


def test_scenario_group_run_rejects_unsupported_spec_type(api_client, tmp_path, monkeypatch):
    client, _store = api_client
    scenario_path = tmp_path / "unsupported.yml"
    scenario_path.write_text(
        "\n".join(
            [
                "version: 1",
                "id: unsupported",
                "type: asgi_replay",
                "project:",
                "  name: sample-service",
                "  root: /abs/sample-service",
                "app:",
                "  import: app.main:app",
                "requests:",
                "  - method: GET",
                "    path: /health",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    response = client.post("/scenario-groups/run", json={"scenario_path": str(scenario_path)})

    assert response.status_code == 400
    assert "http_replay and pytest_profile" in response.json()["detail"]
