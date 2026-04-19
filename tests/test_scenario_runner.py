from __future__ import annotations

import json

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


def test_run_scenario_uses_explicit_route_label_for_route_metrics(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    durations = [14.0]

    def fake_executor(base_url: str, step: ScenarioRequestStep, timeout_seconds: int):
        assert step.path == "/v1/search?q=test"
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
            repeat=1,
            requests=[ScenarioRequestStep(method="GET", path="/v1/search?q=test", route="/search?cache=1")],
            run_id="scenario_route_override",
            label="Scenario Route Override",
        ),
        request_executor=fake_executor,
    )

    assert result["status"] == "created"
    assert result["route_metric_count"] == 1

    requests_path = store.run_dir("scenario_route_override") / "artifacts" / "scenario" / "requests.jsonl"
    requests_record = json.loads(requests_path.read_text(encoding="utf-8").strip())
    assert requests_record["path"] == "/v1/search?q=test"
    assert requests_record["route"] == "/search"

    profile_samples = store.read_json("scenario_route_override", "normalized/profile_samples.json")
    assert profile_samples[0]["route"] == "/search"
    assert profile_samples[0]["method"] == "GET"

    route_metrics = store.read_json("scenario_route_override", "normalized/route_metrics.json")
    assert route_metrics[0]["route"] == "/search"
    assert route_metrics[0]["request_count"] == 1

    manifest = store.read_json("scenario_route_override", "artifacts/manifest.json")
    assert manifest["normalized_files"] == [
        "normalized/edges.json",
        "normalized/issues.json",
        "normalized/line_metrics.json",
        "normalized/profile_samples.json",
        "normalized/route_metrics.json",
        "normalized/summary.json",
        "normalized/symbol_metrics.json",
        "normalized/symbols.json",
    ]


def test_run_scenario_prefers_route_from_response_headers(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    durations = [16.0]

    def fake_executor(base_url: str, step: ScenarioRequestStep, timeout_seconds: int):
        assert step.path == "/v1/items/42?include=details"
        duration_ms = durations.pop(0)
        return {
            "url": f"{base_url.rstrip('/')}/{step.path.lstrip('/')}",
            "status_code": 200,
            "duration_ms": duration_ms,
            "response_headers": {"X-ProfBoard-Route": "/v1/items/{item_id}", "X-ProfBoard-Method": "GET"},
            "response_body": "{\"ok\": true}",
            "error": None,
        }

    result = run_scenario(
        store,
        ScenarioRunRequest(
            base_url="http://example.test",
            scenario="search_smoke",
            target="uvicorn examples.fastapi_app.app.main:app",
            repeat=1,
            requests=[ScenarioRequestStep(method="GET", path="/v1/items/42?include=details")],
            run_id="scenario_route_header",
            label="Scenario Route Header",
        ),
        request_executor=fake_executor,
    )

    assert result["status"] == "created"
    assert result["route_metric_count"] == 1

    requests_path = store.run_dir("scenario_route_header") / "artifacts" / "scenario" / "requests.jsonl"
    request_record = json.loads(requests_path.read_text(encoding="utf-8").splitlines()[0])
    assert request_record["path"] == "/v1/items/42?include=details"
    assert request_record["route"] == "/v1/items/{item_id}"

    profile_samples = store.read_json("scenario_route_header", "normalized/profile_samples.json")
    assert profile_samples[0]["route"] == "/v1/items/{item_id}"

    route_metrics = store.read_json("scenario_route_header", "normalized/route_metrics.json")
    assert route_metrics[0]["route"] == "/v1/items/{item_id}"
    assert route_metrics[0]["request_count"] == 1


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
