from __future__ import annotations

import pytest

from backend.app.schemas import ScenarioRequestStep, ScenarioRunRequest
from backend.app.services.scenario_runner import run_scenario
from backend.app.storage.run_store import RunStore


def _seed_baseline(store: RunStore, run_id: str) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": "2026-04-18T09:00:00",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": None,
            "baseline_of": None,
            "tools_used": ["seed"],
        },
        summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 0.0, "p95_ms": 10.0, "total_issues": 0},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        profile_samples=[
            {
                "profile_kind": "wall",
                "stack": ["request:/v1/search", "search_endpoint"],
                "value": 10.0,
                "unit": "ms",
                "route": "/v1/search",
                "method": "GET",
                "scenario": "search_smoke",
                "source_profiler": "seed",
            }
        ],
        issues=[],
        route_metrics=[
            {
                "route": "/v1/search",
                "method": "GET",
                "request_count": 1,
                "p50_ms": 10.0,
                "p95_ms": 10.0,
                "p99_ms": 10.0,
                "max_ms": 10.0,
                "cpu_pct": 0.0,
                "wall_ms": 10.0,
                "alloc_mb": 0.0,
                "sample_count": 1,
                "error_count": 0,
                "issue_count": 0,
                "hot_score": 10.0,
                "source_profiler": "seed",
                "scenario": "search_smoke",
            }
        ],
    )


def test_run_scenario_persists_request_and_response_artifacts(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    durations = [12.0, 18.0, 24.0, 30.0]

    def fake_executor(base_url: str, step: ScenarioRequestStep, timeout_seconds: int):
        duration_ms = durations.pop(0)
        return {
            "url": f"{base_url.rstrip('/')}/{step.path.lstrip('/')}",
            "status_code": 200,
            "duration_ms": duration_ms,
            "response_headers": {"content-type": "application/json"},
            "response_body": "{\"ok\": true}",
            "error": None,
        }

    result = run_scenario(
        store,
        ScenarioRunRequest(
            base_url="http://example.test",
            scenario="search_smoke",
            target="uvicorn examples.fastapi_app.app.main:app",
            repeat=4,
            requests=[ScenarioRequestStep(method="GET", path="/v1/search")],
            run_id="scenario_run",
            label="Scenario Replay",
        ),
        request_executor=fake_executor,
    )

    assert result["status"] == "created"
    assert result["request_count"] == 1
    assert result["attempt_count"] == 4
    assert result["route_metric_count"] == 1
    assert result["issue_count"] == 0
    assert result["baseline_run_id"] is None

    meta = store.read_json("scenario_run", "meta.json")
    assert meta["scenario"] == "search_smoke"
    assert meta["baseline_of"] is None

    route_metrics = store.read_json("scenario_run", "normalized/route_metrics.json")
    assert len(route_metrics) == 1
    assert route_metrics[0]["route"] == "/v1/search"
    assert route_metrics[0]["request_count"] == 4
    assert route_metrics[0]["p95_ms"] > route_metrics[0]["p50_ms"]

    manifest = store.read_json("scenario_run", "artifacts/manifest.json")
    assert manifest["profiler"] == "scenario_runner"
    assert manifest["raw_artifact_path"].endswith("/artifacts/scenario/requests.jsonl")
    assert "normalized/route_metrics.json" in manifest["normalized_files"]


def test_run_scenario_rejects_empty_request_list(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")

    req = ScenarioRunRequest.model_construct(
        base_url="http://example.test",
        requests=[],
        repeat=1,
        timeout_seconds=10,
        run_id="scenario_empty",
        label="Scenario Empty",
        scenario="search_smoke",
        target="uvicorn examples.fastapi_app.app.main:app",
        base_run_id=None,
    )

    with pytest.raises(ValueError, match="scenario request list cannot be empty"):
        run_scenario(store, req, request_executor=lambda *_args: {})


def test_run_scenario_creates_regression_issue_against_baseline(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    _seed_baseline(store, "baseline_run")
    durations = [20.0, 25.0, 30.0, 35.0]

    def fake_executor(base_url: str, step: ScenarioRequestStep, timeout_seconds: int):
        duration_ms = durations.pop(0)
        return {
            "url": f"{base_url.rstrip('/')}/{step.path.lstrip('/')}",
            "status_code": 200,
            "duration_ms": duration_ms,
            "response_headers": {"content-type": "application/json"},
            "response_body": "{\"ok\": true}",
            "error": None,
        }

    result = run_scenario(
        store,
        ScenarioRunRequest(
            base_url="http://example.test",
            scenario="search_smoke",
            target="uvicorn examples.fastapi_app.app.main:app",
            base_run_id="baseline_run",
            repeat=4,
            requests=[ScenarioRequestStep(method="GET", path="/v1/search")],
            run_id="scenario_regression",
            label="Scenario Regression",
        ),
        request_executor=fake_executor,
    )

    assert result["baseline_run_id"] == "baseline_run"
    assert result["issue_count"] >= 1

    issues = store.read_json("scenario_regression", "normalized/issues.json")
    assert any(issue["issue_kind"] == "request_regression" for issue in issues)
    assert any(issue["target_ref"] == "/v1/search" for issue in issues)

    route_metrics = store.read_json("scenario_regression", "normalized/route_metrics.json")
    assert route_metrics[0]["issue_count"] >= 1
