from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers import scenario_groups as scenario_groups_router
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
) -> str:
    spec_path = tmp_path / f"{scenario_id}.yml"
    spec_path.write_text(
        "\n".join(
            [
                "version: 1",
                f"id: {scenario_id}",
                "type: pytest_profile",
                "project:",
                "  name: sample-service",
                "  root: /abs/sample-service",
                "command:",
                f"  run: {command_run}",
                "  cwd: /abs/sample-service",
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
