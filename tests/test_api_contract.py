from __future__ import annotations

import json
import importlib
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers import analysis as analysis_router
from backend.app.routers import exports as exports_router
from backend.app.routers import profiles as profiles_router
from backend.app.routers import scenarios as scenarios_router
from backend.app.routers import runs as runs_router
from backend.app.services.issue_annotations import issue_key_from_issue
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.services.profile_sessions import ProfileSessionManager
from backend.app.storage.run_store import RunStore


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    ingest_service = ProfileIngestService(store=store)
    session_manager = ProfileSessionManager(store=store, ingest_service=ingest_service)

    monkeypatch.setattr(analysis_router, "store", store)
    monkeypatch.setattr(exports_router, "store", store)
    monkeypatch.setattr(runs_router, "store", store)
    monkeypatch.setattr(profiles_router, "store", store)
    monkeypatch.setattr(scenarios_router, "store", store)
    monkeypatch.setattr(profiles_router, "ingest_service", ingest_service)
    monkeypatch.setattr(profiles_router, "session_manager", session_manager)

    return TestClient(app), store


def _ci_import_route_available() -> bool:
    return any(getattr(route, "path", None) == "/ci/import" and "POST" in getattr(route, "methods", set()) for route in app.routes)


def _pr_comment_export_route_available() -> bool:
    return any(
        getattr(route, "path", None) == "/runs/{run_id}/exports/pr-comment" and "POST" in getattr(route, "methods", set())
        for route in app.routes
    )


def _patch_route_scoped_stores(monkeypatch, store: RunStore) -> None:
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        module_name = getattr(endpoint, "__module__", None)
        if not module_name:
            continue
        module = importlib.import_module(module_name)
        if hasattr(module, "store"):
            monkeypatch.setattr(module, "store", store)
        for value in vars(module).values():
            if hasattr(value, "store"):
                monkeypatch.setattr(value, "store", store, raising=False)


def _normalize_ci_import_response(body: dict[str, object]) -> dict[str, object]:
    def pick(*names: str) -> object:
        for name in names:
            if name in body:
                return body[name]
        raise AssertionError(f"missing import response field, expected one of: {', '.join(names)}")

    return {
        "run_id": pick("run_id", "id"),
        "status": pick("status", "state"),
        "source_kind": pick("source_kind", "source_type", "kind"),
        "source_path": pick("source_path", "source", "source_dir"),
        "imported_path": pick("imported_path", "imported_dir", "path"),
        "manifest_path": pick("manifest_path", "artifact_manifest_path"),
        "file_count": pick("file_count", "imported_file_count", "artifact_count"),
        "warnings": pick("warnings", "warning_messages", "messages"),
    }


def write_json(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def seed_run(store: RunStore, run_id: str) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": "2026-04-18T10:30:00",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": "def5678",
            "baseline_of": None,
            "tools_used": ["mock_pyspy"],
        },
        summary={"cpu_total_pct": 96.8, "peak_alloc_mb": 168.0, "p95_ms": 188.0, "total_issues": 1},
        symbols=[{"symbol_id": "sym::route", "name": "search_endpoint", "qualname": "search_endpoint", "file_path": "app/main.py", "kind": "route", "start_line": 1, "end_line": 10, "tags": []}],
        edges=[],
        symbol_metrics=[{"symbol_id": "sym::route", "cpu_pct": 7.0, "wall_ms": 34.0, "alloc_mb": 4.0, "invocations": 200, "hot_score": 61.0}],
        line_metrics=[],
        profile_samples=[
            {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint", "search"], "value": 180, "unit": "samples", "route": "/v1/search"},
            {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint", "search"], "value": 73, "unit": "ms", "route": "/v1/search"},
            {"profile_kind": "alloc", "stack": ["request:/v1/search", "search_endpoint", "build_embedding_batch"], "value": 64, "unit": "mb", "route": "/v1/search"},
        ],
        issues=[
            {"run_id": run_id, "issue_kind": "request_regression", "target_type": "route", "target_ref": "/v1/search", "score": 79.0, "severity": "high", "summary": "route regression", "evidence": {"p95_ms": 188.0}},
        ],
    )
    write_json(
        store.run_dir(run_id) / "artifacts" / "manifest.json",
        {
            "profiler": "py-spy",
            "raw_artifact_path": str(store.run_dir(run_id) / "artifacts" / "pyspy" / "profile.speedscope.json"),
            "source_artifact_path": "/tmp/source/profile.speedscope.json",
            "raw_metadata": {"artifact_path": "/tmp/source/profile.speedscope.json"},
        },
    )


def seed_compare_run(
    store: RunStore,
    run_id: str,
    *,
    created_at: str,
    baseline_of: str | None = None,
    scenario: str = "search_smoke",
    target: str = "uvicorn examples.fastapi_app.app.main:app",
    cpu_total_pct: float,
    peak_alloc_mb: float,
    p95_ms: float,
    total_issues: int,
    hot_score: float,
    issue_score: float,
) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": created_at,
            "scenario": scenario,
            "target": target,
            "git_sha": run_id,
            "baseline_of": baseline_of,
            "tools_used": ["mock_pyspy"],
        },
        summary={
            "cpu_total_pct": cpu_total_pct,
            "peak_alloc_mb": peak_alloc_mb,
            "p95_ms": p95_ms,
            "total_issues": total_issues,
        },
        symbols=[
            {
                "symbol_id": "sym::route",
                "name": "search_endpoint",
                "qualname": "search_endpoint",
                "file_path": "app/main.py",
                "kind": "route",
                "start_line": 1,
                "end_line": 10,
                "tags": [],
            }
        ],
        edges=[],
        symbol_metrics=[
            {
                "symbol_id": "sym::route",
                "cpu_pct": 7.0,
                "wall_ms": 34.0,
                "alloc_mb": 4.0,
                "invocations": 200,
                "hot_score": hot_score,
            }
        ],
        line_metrics=[],
        profile_samples=[
            {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint", "search"], "value": 180, "unit": "samples", "route": "/v1/search"},
            {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint", "search"], "value": 73, "unit": "ms", "route": "/v1/search"},
            {"profile_kind": "alloc", "stack": ["request:/v1/search", "search_endpoint", "build_embedding_batch"], "value": 64, "unit": "mb", "route": "/v1/search"},
        ],
        issues=[
            {
                "run_id": run_id,
                "issue_kind": "request_regression",
                "target_type": "route",
                "target_ref": "/v1/search",
                "score": issue_score,
                "severity": "high",
                "summary": "route regression",
                "evidence": {"p95_ms": p95_ms},
            }
        ],
    )


def _run_git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _init_git_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    _run_git(repo_root, "init")
    _run_git(repo_root, "config", "user.email", "test@example.com")
    _run_git(repo_root, "config", "user.name", "Test User")

    module_dir = repo_root / "app"
    module_dir.mkdir()
    module_file = module_dir / "module.py"
    module_file.write_text("def value():\n    return 1\n", encoding="utf-8")
    _run_git(repo_root, "add", "app/module.py")
    _run_git(repo_root, "commit", "-m", "base")
    base_sha = _run_git(repo_root, "rev-parse", "HEAD")

    module_file.write_text("def value():\n    return 2\n\n\ndef extra():\n    return 3\n", encoding="utf-8")
    _run_git(repo_root, "add", "app/module.py")
    _run_git(repo_root, "commit", "-m", "head")
    head_sha = _run_git(repo_root, "rev-parse", "HEAD")
    return repo_root, base_sha, head_sha


def seed_git_diff_run(
    store: RunStore,
    run_id: str,
    *,
    repo_root: Path,
    git_sha: str,
    baseline_of: str | None = None,
) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": "2026-04-18T10:00:00",
            "scenario": "git_diff_demo",
            "target": "demo",
            "repo_root": str(repo_root),
            "git_sha": git_sha,
            "baseline_of": baseline_of,
            "tools_used": ["static_analyzer"],
        },
        summary={"cpu_total_pct": 1.0, "peak_alloc_mb": 2.0, "p95_ms": 3.0, "total_issues": 0},
        symbols=[
            {
                "symbol_id": "sym::value",
                "name": "value",
                "qualname": "app.module::value",
                "file_path": "app/module.py",
                "kind": "function",
                "start_line": 1,
                "end_line": 2,
                "tags": [],
            }
        ],
        edges=[],
        symbol_metrics=[
            {
                "symbol_id": "sym::value",
                "cpu_pct": 1.0,
                "wall_ms": 1.0,
                "alloc_mb": 0.0,
                "invocations": 1,
                "hot_score": 1.0,
            }
        ],
        line_metrics=[],
        profile_samples=[],
        issues=[],
    )


def seed_annotated_run(store: RunStore, run_id: str) -> str:
    issue = {
        "run_id": run_id,
        "issue_kind": "request_regression",
        "target_type": "route",
        "target_ref": "/v1/search",
        "score": 79.0,
        "severity": "high",
        "summary": "route regression",
        "evidence": {"route": "/v1/search", "p95_ms": 188.0},
    }
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": "2026-04-18T10:00:00",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": "abc1234",
            "baseline_of": None,
            "tools_used": ["mock_pyspy"],
        },
        summary={"cpu_total_pct": 96.8, "peak_alloc_mb": 168.0, "p95_ms": 188.0, "total_issues": 2},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=[
            {
                "route": "/v1/search",
                "method": "GET",
                "request_count": 3,
                "p50_ms": 120.0,
                "p95_ms": 188.0,
                "p99_ms": 188.0,
                "max_ms": 188.0,
                "cpu_pct": 100.0,
                "wall_ms": 188.0,
                "alloc_mb": 64.0,
                "sample_count": 3,
                "error_count": 1,
                "issue_count": 1,
                "hot_score": 79.0,
                "source_profiler": "mock_pyspy",
                "scenario": "search_smoke",
            }
        ],
        profile_samples=[],
        issues=[
            issue,
            {
                "run_id": run_id,
                "issue_kind": "cpu_hotspot",
                "target_type": "function",
                "target_ref": "app/services.py::search",
                "score": 66.0,
                "severity": "medium",
                "summary": "hot path",
                "evidence": {"cpu_pct": 18.0},
            },
        ],
    )
    return issue_key_from_issue(issue)


def test_existing_run_endpoints_keep_backward_compatible_shapes(api_client):
    client, store = api_client
    seed_run(store, "demo_target")

    runs_response = client.get("/runs")
    assert runs_response.status_code == 200
    assert runs_response.json() == [
        {
            "run_id": "demo_target",
            "label": "demo_target",
            "created_at": "2026-04-18T10:30:00",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": "def5678",
            "baseline_of": None,
            "tools_used": ["mock_pyspy"],
        }
    ]

    run_response = client.get("/runs/demo_target")
    assert run_response.status_code == 200
    assert set(run_response.json()) == {"meta", "summary", "issue_count"}
    assert run_response.json()["meta"]["run_id"] == "demo_target"
    assert run_response.json()["summary"]["p95_ms"] == 188.0
    assert run_response.json()["issue_count"] == 1


def test_route_metrics_and_manifest_endpoints_return_contract_data(api_client):
    client, store = api_client
    seed_run(store, "demo_target")

    route_metrics_response = client.get("/runs/demo_target/route-metrics")
    assert route_metrics_response.status_code == 200
    assert route_metrics_response.json() == [
        {
            "route": "/v1/search",
            "method": None,
            "request_count": 1,
            "p50_ms": 73.0,
            "p95_ms": 73.0,
            "p99_ms": 73.0,
            "max_ms": 73.0,
            "cpu_pct": 100.0,
            "wall_ms": 73.0,
            "alloc_mb": 64.0,
            "sample_count": 3,
            "error_count": 0,
            "hot_score": 46.06,
            "source_profiler": None,
            "scenario": None,
            "issue_count": 1,
        }
    ]

    manifest_response = client.get("/runs/demo_target/artifacts/manifest")
    assert manifest_response.status_code == 200
    assert manifest_response.json()["profiler"] == "py-spy"
    assert manifest_response.json()["raw_artifact_path"].endswith("/runs/demo_target/artifacts/pyspy/profile.speedscope.json")
    assert manifest_response.json()["source_artifact_path"] == "/tmp/source/profile.speedscope.json"


def test_ci_import_endpoint_exposes_stable_contract_shape(api_client, tmp_path, monkeypatch):
    if not _ci_import_route_available():
        pytest.skip("POST /ci/import is not available in this checkout")

    client, store = api_client
    _patch_route_scoped_stores(monkeypatch, store)

    source = tmp_path / "ci-import-source"
    (source / "normalized").mkdir(parents=True)
    (source / "artifacts" / "raw").mkdir(parents=True)
    write_json(
        source / "meta.json",
        {
            "run_id": "ci_import_demo",
            "label": "ci import demo",
            "created_at": "2026-04-18T10:00:00",
            "scenario": "ci_import",
            "target": "demo",
            "tools_used": ["ci-import"],
        },
    )
    write_json(source / "normalized" / "summary.json", {"cpu_total_pct": 1.0, "peak_alloc_mb": 2.0, "p95_ms": 3.0, "total_issues": 0})
    write_json(source / "normalized" / "issues.json", [])
    write_json(source / "artifacts" / "raw" / "profile.json", {"samples": []})
    write_json(
        source / "artifacts" / "manifest.json",
        {
            "manifest_version": 1,
            "profiler": "ci-import",
            "raw_artifact_path": str(source / "artifacts" / "raw" / "profile.json"),
            "source_artifact_path": str(source),
            "raw_metadata": {"artifact_path": str(source / "artifacts" / "raw" / "profile.json")},
            "artifacts": [],
            "normalized_files": ["normalized/issues.json", "normalized/summary.json"],
        },
    )

    response = client.post(
        "/ci/import",
        json={
            "source_kind": "directory",
            "source_path": str(source),
            "run_id": "ci_import_demo",
            "overwrite": True,
        },
    )

    assert response.status_code == 200
    body = _normalize_ci_import_response(response.json())
    assert set(body) == {"run_id", "status", "source_kind", "source_path", "imported_path", "manifest_path", "file_count", "warnings"}
    assert body["run_id"] == "ci_import_demo"
    assert body["status"] in {"created", "imported", "ok"}
    assert body["source_kind"] in {"directory", "dir", "local_dir"}
    assert body["source_path"] == str(source)
    assert Path(str(body["imported_path"])) == store.run_dir("ci_import_demo")
    assert body["manifest_path"] == str(store.run_dir("ci_import_demo") / "artifacts" / "manifest.json")
    assert body["file_count"] == 5
    assert body["warnings"] == []


def test_code_map_endpoint_includes_git_diff_overlay(api_client, tmp_path):
    client, store = api_client
    repo_root, base_sha, head_sha = _init_git_repo(tmp_path)
    seed_git_diff_run(store, "base", repo_root=repo_root, git_sha=base_sha)
    seed_git_diff_run(store, "target", repo_root=repo_root, git_sha=head_sha, baseline_of="base")

    code_map_response = client.get("/runs/target/code-map")
    assert code_map_response.status_code == 200
    body = code_map_response.json()
    assert body["git_diff"]["computed"] is True
    assert body["git_diff"]["base_run_id"] == "base"
    assert body["git_diff"]["changed_file_paths"] == ["app/module.py"]
    assert body["git_diff"]["changed_symbol_ids"] == ["sym::value"]
    assert body["git_diff"]["changed_symbol_count"] == 1

    git_diff_response = client.get("/runs/target/git-diff")
    assert git_diff_response.status_code == 200
    assert git_diff_response.json()["changed_file_paths"] == ["app/module.py"]


def test_compare_endpoint_uses_explicit_base_run_id_and_auto_selected_baseline(api_client):
    client, store = api_client
    seed_compare_run(
        store,
        "explicit_base",
        created_at="2026-04-18T09:00:00",
        cpu_total_pct=70.0,
        peak_alloc_mb=50.0,
        p95_ms=120.0,
        total_issues=2,
        hot_score=30.0,
        issue_score=50.0,
    )
    seed_compare_run(
        store,
        "meta_base",
        created_at="2026-04-18T09:30:00",
        cpu_total_pct=72.0,
        peak_alloc_mb=55.0,
        p95_ms=130.0,
        total_issues=3,
        hot_score=35.0,
        issue_score=60.0,
    )
    seed_compare_run(
        store,
        "target",
        created_at="2026-04-18T10:00:00",
        baseline_of="meta_base",
        cpu_total_pct=82.0,
        peak_alloc_mb=80.0,
        p95_ms=160.0,
        total_issues=4,
        hot_score=65.0,
        issue_score=90.0,
    )

    explicit_response = client.get("/compare", params={"target_run_id": "target", "base_run_id": "explicit_base"})
    omitted_response = client.get("/compare", params={"target_run_id": "target"})

    assert explicit_response.status_code == 200
    assert omitted_response.status_code == 200
    assert explicit_response.json()["base_run_id"] == "explicit_base"
    assert omitted_response.json()["base_run_id"] == "meta_base"

    expected_compare_keys = {
        "base_run_id",
        "target_run_id",
        "baseline_selection",
        "summary",
        "symbol_deltas",
        "issue_deltas",
    }
    assert set(explicit_response.json()) == expected_compare_keys
    assert set(omitted_response.json()) == expected_compare_keys
    assert explicit_response.json()["baseline_selection"]["selected_by"] == "explicit"
    assert explicit_response.json()["baseline_selection"]["baseline_selection"] == "explicit"
    assert omitted_response.json()["baseline_selection"]["selected_by"] == "target_baseline_of"
    assert omitted_response.json()["baseline_selection"]["baseline_selection"] == "auto"
    assert explicit_response.json()["summary"] == {
        "cpu_total_delta_pct": 12.0,
        "alloc_peak_delta_mb": 30.0,
        "p95_delta_ms": 40.0,
        "issue_count_delta": 2.0,
    }
    assert omitted_response.json()["summary"] == {
        "cpu_total_delta_pct": 10.0,
        "alloc_peak_delta_mb": 25.0,
        "p95_delta_ms": 30.0,
        "issue_count_delta": 1.0,
    }


def test_compare_endpoint_returns_404_for_missing_runs_and_no_baseline(api_client, monkeypatch):
    client, store = api_client
    seed_compare_run(
        store,
        "target",
        created_at="2026-04-18T10:00:00",
        baseline_of="target",
        cpu_total_pct=82.0,
        peak_alloc_mb=80.0,
        p95_ms=160.0,
        total_issues=4,
        hot_score=65.0,
        issue_score=90.0,
    )
    monkeypatch.setenv("PROFBOARD_DEFAULT_BASELINE", "target")

    no_baseline_response = client.get("/compare", params={"target_run_id": "target"})
    missing_target_response = client.get("/compare", params={"target_run_id": "missing"})
    missing_base_response = client.get("/compare", params={"target_run_id": "target", "base_run_id": "missing"})

    assert no_baseline_response.status_code == 404
    assert no_baseline_response.json()["detail"]["selected"] is False
    assert no_baseline_response.json()["detail"]["base_run_id"] is None
    assert missing_target_response.status_code == 404
    assert missing_target_response.json()["detail"] == "target run not found"
    assert missing_base_response.status_code == 404
    assert missing_base_response.json()["detail"] == "base run not found"


def test_scenario_replay_endpoint_creates_run_and_artifacts(api_client, monkeypatch):
    client, store = api_client
    durations = [12.0, 18.0, 24.0, 30.0]

    def fake_executor(base_url: str, step, timeout_seconds: int):
        duration_ms = durations.pop(0)
        return {
            "url": f"{base_url.rstrip('/')}/{step.path.lstrip('/')}",
            "status_code": 200,
            "duration_ms": duration_ms,
            "response_headers": {"content-type": "application/json"},
            "response_body": "{\"ok\": true}",
            "error": None,
        }

    monkeypatch.setattr("backend.app.services.scenario_runner.execute_http_request", fake_executor)

    response = client.post(
        "/scenarios/replay",
        json={
            "base_url": "http://example.test",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "repeat": 4,
            "timeout_seconds": 5,
            "requests": [{"method": "GET", "path": "/v1/search?q=test", "route": "/search?cache=1", "headers": {}}],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "created"
    assert body["request_count"] == 1
    assert body["attempt_count"] == 4
    assert body["route_metric_count"] == 1
    assert body["issue_count"] == 0

    manifest = store.read_json(body["run_id"], "artifacts/manifest.json")
    assert manifest["profiler"] == "scenario_runner"
    assert manifest["raw_artifact_path"].endswith("/artifacts/scenario/requests.jsonl")
    assert "normalized/route_metrics.json" in manifest["normalized_files"]

    requests_path = store.run_dir(body["run_id"]) / "artifacts" / "scenario" / "requests.jsonl"
    request_record = json.loads(requests_path.read_text(encoding="utf-8").splitlines()[0])
    assert request_record["path"] == "/v1/search?q=test"
    assert request_record["route"] == "/search"

    route_metrics = store.read_json(body["run_id"], "normalized/route_metrics.json")
    assert route_metrics[0]["request_count"] == 4
    assert route_metrics[0]["route"] == "/search"
    assert route_metrics[0]["p95_ms"] > route_metrics[0]["p50_ms"]


def test_profiles_ingest_applies_route_context_and_preserves_manifest_shape(api_client, tmp_path):
    client, store = api_client
    source = tmp_path / "input" / "profile.speedscope.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        json.dumps(
            {
                "shared": {"frames": [{"name": "root", "file": "app.py", "line": 1}]},
                "profiles": [{"samples": [[0]], "weights": [2]}],
            }
        ),
        encoding="utf-8",
    )

    response = client.post(
        "/profiles/ingest",
        json={
            "profiler": "py-spy",
            "artifact_path": str(source),
            "run_id": "ingested",
            "route": "/v1/search",
            "method": "GET",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "created"
    assert body["artifact_path"].endswith("/runs/ingested/artifacts/pyspy/profile.speedscope.json")

    manifest = store.read_json("ingested", "artifacts/manifest.json")
    assert manifest["manifest_version"] == 1
    assert manifest["raw_artifact_path"] == body["artifact_path"]
    assert manifest["source_artifact_path"] == str(source.resolve())
    assert "normalized/route_metrics.json" in manifest["normalized_files"]
    assert manifest["artifacts"][0]["path"] == body["artifact_path"]

    route_metrics = store.read_normalized_list("ingested", "route_metrics.json")
    assert len(route_metrics) == 1
    assert route_metrics[0]["route"] == "/v1/search"
    assert route_metrics[0]["method"] == "GET"
    assert route_metrics[0]["request_count"] == 1


def test_profiles_ingest_wires_memray_stats_export_request_and_response(api_client, tmp_path, monkeypatch):
    client, _store = api_client
    source = tmp_path / "input" / "memray.stats.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        json.dumps(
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
            }
        ),
        encoding="utf-8",
    )

    captured: dict[str, object] = {}

    class FakeIngestService:
        def ingest(
            self,
            *,
            profiler: str,
            artifact_path: str,
            run_id: str | None = None,
            label: str | None = None,
            scenario: str | None = None,
            target: str | None = None,
            route: str | None = None,
            method: str | None = None,
            additional_artifacts=None,
        ) -> dict[str, object]:
            captured.update(
                {
                    "profiler": profiler,
                    "artifact_path": artifact_path,
                    "run_id": run_id,
                    "label": label,
                    "scenario": scenario,
                    "target": target,
                    "route": route,
                    "method": method,
                    "additional_artifacts": additional_artifacts,
                }
            )
            return {
                "run_id": run_id,
                "status": "created",
                "profiler": profiler,
                "artifact_path": artifact_path,
                "symbol_count": 1,
                "line_metric_count": 0,
                "sample_count": 1,
                "issue_count": 0,
            }

    monkeypatch.setattr(profiles_router, "ingest_service", FakeIngestService())

    response = client.post(
        "/profiles/ingest",
        json={
            "profiler": "memray",
            "artifact_path": str(source),
            "run_id": "memray_stats_export",
            "label": "memray stats export",
            "scenario": "memray_run",
            "target": "python -m app",
            "route": "/v1/search",
            "method": "GET",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "run_id": "memray_stats_export",
        "status": "created",
        "profiler": "memray",
        "artifact_path": str(source),
        "symbol_count": 1,
        "line_metric_count": 0,
        "sample_count": 1,
        "issue_count": 0,
    }
    assert captured == {
        "profiler": "memray",
        "artifact_path": str(source),
        "run_id": "memray_stats_export",
        "label": "memray stats export",
        "scenario": "memray_run",
        "target": "python -m app",
        "route": "/v1/search",
        "method": "GET",
        "additional_artifacts": None,
    }


def test_profiles_attach_preserves_route_context_through_planned_session_and_ingest(api_client, tmp_path):
    client, store = api_client

    attach_response = client.post(
        "/profiles/attach",
        json={
            "profiler": "py-spy",
            "pid": 12345,
            "run_id": "pyspy_live_001",
            "route": "/v1/search",
            "method": "POST",
            "execute": False,
        },
    )
    assert attach_response.status_code == 200
    body = attach_response.json()
    assert body["status"] == "planned"
    assert body["route"] == "/v1/search"
    assert body["method"] == "POST"

    session_path = store.read_json("pyspy_live_001", f"sessions/{body['session_id']}.json")
    assert session_path["route"] == "/v1/search"
    assert session_path["method"] == "POST"

    write_json(
        Path(body["artifact_path"]),
        {
            "shared": {
                "frames": [
                    {"name": "root", "file": "app.py", "line": 1},
                    {"name": "hot", "file": "app.py", "line": 2},
                ]
            },
            "profiles": [{"samples": [[0, 1]], "weights": [1]}],
        },
    )

    class FakeProcess:
        returncode = 0

        def communicate(self):
            return "", ""

    profiles_router.session_manager.sessions[body["session_id"]].process = FakeProcess()
    profiles_router.session_manager._wait_and_ingest(session_id=body["session_id"], label=None, scenario=None)

    route_metrics = store.read_normalized_list("pyspy_live_001", "route_metrics.json")
    assert len(route_metrics) == 1
    assert route_metrics[0]["route"] == "/v1/search"
    assert route_metrics[0]["method"] == "POST"
    assert route_metrics[0]["request_count"] == 1

    completed_session = store.read_json("pyspy_live_001", f"sessions/{body['session_id']}.json")
    assert completed_session["status"] == "completed"
    assert completed_session["route"] == "/v1/search"
    assert completed_session["method"] == "POST"


def test_profiles_adapters_list_and_austin_attach_contract(api_client):
    client, store = api_client

    adapters_response = client.get("/profiles/adapters")
    assert adapters_response.status_code == 200
    adapters = adapters_response.json()
    assert any(adapter["name"] == "austin" and adapter["supports_attach"] is True for adapter in adapters)
    assert all(adapter["name"] != "pyroscope" for adapter in adapters)

    attach_response = client.post(
        "/profiles/attach",
        json={"profiler": "austin", "pid": 12345, "run_id": "austin_live_001", "execute": False},
    )
    assert attach_response.status_code == 200
    body = attach_response.json()
    assert body["profiler"] == "austin"
    assert body["status"] == "planned"
    assert body["command"][0] == "austin"
    assert body["artifact_path"].endswith("/runs/austin_live_001/artifacts/austin/profile.mojo")
    assert store.read_json("austin_live_001", f"sessions/{body['session_id']}.json")["profiler"] == "austin"


def test_profiles_memray_run_contract_forwards_workflow_args(api_client, tmp_path, monkeypatch):
    client, store = api_client
    project_root = tmp_path / "project"
    cwd = project_root / "tests"
    captured: dict[str, object] = {}

    def fake_run_memray_once(**kwargs):
        captured.update(kwargs)
        return {
            "run_id": "memray_live_001",
            "status": "created",
            "profiler": "memray",
            "artifact_path": str(project_root / "runs" / "memray_live_001" / "artifacts" / "memray" / "memray.stats.json"),
            "capture_path": str(project_root / "runs" / "memray_live_001" / "artifacts" / "memray" / "memray.bin"),
            "flamegraph_path": str(project_root / "runs" / "memray_live_001" / "artifacts" / "memray" / "flamegraph.html"),
            "manifest_path": str(project_root / "runs" / "memray_live_001" / "artifacts" / "manifest.json"),
            "returncode": 0,
            "stdout": "memray ok",
            "stderr": "",
        }

    monkeypatch.setattr(profiles_router, "run_memray_once", fake_run_memray_once)

    response = client.post(
        "/profiles/memray/run",
        json={
            "command": "python -m pytest -q tests/test_suite.py",
            "project_root": str(project_root),
            "cwd": str(cwd),
            "run_id": "memray_live_001",
            "label": "memray live run",
            "scenario": "memray_smoke",
            "target": "pytest -q tests/test_suite.py",
            "generate_flamegraph": False,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "created"
    assert body["profiler"] == "memray"
    assert body["artifact_path"].endswith("/artifacts/memray/memray.stats.json")
    assert body["capture_path"].endswith("/artifacts/memray/memray.bin")
    assert body["flamegraph_path"].endswith("/artifacts/memray/flamegraph.html")
    assert body["manifest_path"].endswith("/artifacts/manifest.json")
    assert body["stdout"] == "memray ok"
    assert body["stderr"] == ""
    assert captured["store"] is store
    assert captured["command"] == "python -m pytest -q tests/test_suite.py"
    assert captured["project_root"] == project_root
    assert captured["cwd"] == cwd
    assert captured["run_id"] == "memray_live_001"
    assert captured["label"] == "memray live run"
    assert captured["scenario"] == "memray_smoke"
    assert captured["target"] == "pytest -q tests/test_suite.py"
    assert captured["generate_flamegraph"] is False


def test_profiles_memray_run_defaults_project_root_to_dot_when_omitted(api_client, tmp_path, monkeypatch):
    client, store = api_client
    cwd = tmp_path / "project" / "tests"
    captured: dict[str, object] = {}

    def fake_run_memray_once(**kwargs):
        captured.update(kwargs)
        return {
            "run_id": "memray_default_root",
            "status": "created",
            "profiler": "memray",
            "artifact_path": str(tmp_path / "runs" / "memray_default_root" / "artifacts" / "memray" / "memray.stats.json"),
            "capture_path": str(tmp_path / "runs" / "memray_default_root" / "artifacts" / "memray" / "memray.bin"),
            "stats_path": str(tmp_path / "runs" / "memray_default_root" / "artifacts" / "memray" / "memray.stats.json"),
            "flamegraph_path": None,
            "manifest_path": str(tmp_path / "runs" / "memray_default_root" / "artifacts" / "manifest.json"),
            "command": ["memray", "run"],
            "stats_command": ["memray", "stats"],
            "flamegraph_command": None,
            "returncode": 0,
            "stats_returncode": 0,
            "flamegraph_returncode": None,
            "stdout": "",
            "stderr": "",
            "symbol_count": 0,
            "line_metric_count": 0,
            "sample_count": 0,
            "issue_count": 0,
        }

    monkeypatch.setattr(profiles_router, "run_memray_once", fake_run_memray_once)

    response = client.post(
        "/profiles/memray/run",
        json={
            "command": "python -m pytest -q",
            "cwd": str(cwd),
            "run_id": "memray_default_root",
            "generate_flamegraph": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["run_id"] == "memray_default_root"
    assert captured["store"] is store
    assert captured["project_root"] == Path(".")
    assert captured["cwd"] == cwd


def test_issue_annotation_crud_pin_toggle_and_markdown_export(api_client):
    client, store = api_client
    issue_key = seed_annotated_run(store, "annotated_run")

    issues_response = client.get("/runs/annotated_run/issues")
    assert issues_response.status_code == 200
    assert "annotation" not in issues_response.json()[0]

    issues_with_annotations = client.get("/runs/annotated_run/issues", params={"include_annotations": True})
    assert issues_with_annotations.status_code == 200
    assert issues_with_annotations.json()[0]["issue_key"] == issue_key
    assert issues_with_annotations.json()[0]["pinned"] is False
    assert issues_with_annotations.json()[0]["annotation"] is None

    issue_annotations = client.get("/runs/annotated_run/issue-annotations")
    assert issue_annotations.status_code == 200
    assert issue_annotations.json() == {"run_id": "annotated_run", "annotations": []}

    updated = client.put(
        f"/runs/annotated_run/issues/{issue_key}/annotation",
        json={"note": "triage complete", "status": "investigating", "labels": ["backend", "p1"], "pinned": False},
    )
    assert updated.status_code == 200
    assert updated.json()["issue_key"] == issue_key
    assert updated.json()["note"] == "triage complete"
    assert updated.json()["labels"] == ["backend", "p1"]
    assert updated.json()["pinned"] is False

    pinned = client.post(f"/runs/annotated_run/issues/{issue_key}/pin")
    assert pinned.status_code == 200
    assert pinned.json()["issue_key"] == issue_key
    assert pinned.json()["pinned"] is True

    annotations_after_pin = client.get("/runs/annotated_run/issue-annotations")
    assert annotations_after_pin.status_code == 200
    assert annotations_after_pin.json()["annotations"] == [pinned.json()]

    export_response = client.post(
        "/runs/annotated_run/exports/markdown",
        json={"include_annotations": True, "include_unpinned_issues": False, "max_issues": 10},
    )
    assert export_response.status_code == 200
    export_body = export_response.json()
    assert export_body["content_type"] == "text/markdown"
    assert export_body["artifact_path"].endswith("/runs/annotated_run/artifacts/reports/profboard-summary.md")
    assert export_body["manifest_path"].endswith("/runs/annotated_run/artifacts/manifest.json")
    assert export_body["issue_count"] == 1
    assert export_body["pinned_issue_count"] == 1
    assert export_body["route_metric_count"] == 1
    assert export_body["sections"] == ["run", "summary", "pinned_issues", "top_issues", "route_metrics", "artifacts"]
    assert "## Pinned Issues" in export_body["markdown"]
    assert "triage complete" in export_body["markdown"]

    unpinned = client.delete(f"/runs/annotated_run/issues/{issue_key}/pin")
    assert unpinned.status_code == 200
    assert unpinned.json()["pinned"] is False

    deleted = client.delete(f"/runs/annotated_run/issues/{issue_key}/annotation")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert deleted.json()["annotation"] == unpinned.json()

    issues_after_delete = client.get("/runs/annotated_run/issues", params={"include_annotations": True})
    assert issues_after_delete.status_code == 200
    assert issues_after_delete.json()[0]["annotation"] is None
    assert issues_after_delete.json()[0]["pinned"] is False


def test_pr_comment_export_returns_200_without_resolved_baseline(api_client):
    client, store = api_client
    seed_run(store, "solo_target")

    response = client.post(
        "/runs/solo_target/exports/pr-comment",
        json={"base_run_id": "missing_base", "max_issues": 1, "max_routes": 1, "max_regressions": 1, "regression_only": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["content_type"] == "text/markdown"
    assert body["artifact_path"].endswith("/runs/solo_target/artifacts/reports/profboard-pr-comment.md")
    assert body["manifest_path"].endswith("/runs/solo_target/artifacts/manifest.json")
    assert body["base_run_id"] is None
    assert body["baseline_selection"]["selected"] is False
    assert body["compare_summary"] is None
    assert body["route_metric_count"] == 1
    assert body["sections"] == ["run", "summary", "top_issues", "route_metrics"]
    assert "baseline_compare" not in body["sections"]
    assert "top_regressions" not in body["sections"]
    assert "### Baseline Compare" not in body["markdown"]
    assert "### Top Regressions" not in body["markdown"]

    manifest = store.read_artifact_manifest("solo_target")
    assert any(
        item.get("kind") == "report"
        and item.get("role") == "pr_comment_export"
        and item.get("content_type") == "text/markdown"
        and item.get("path") == body["artifact_path"]
        for item in manifest["artifacts"]
    )


def test_pr_comment_export_contract_preserves_markdown_and_manifest(api_client):
    if not _pr_comment_export_route_available():
        pytest.skip("POST /runs/{run_id}/exports/pr-comment is not available in this checkout")

    client, store = api_client
    issue_key = seed_annotated_run(store, "pr_comment_run")

    updated = client.put(
        f"/runs/pr_comment_run/issues/{issue_key}/annotation",
        json={"note": "triage | ready\nnext step", "status": "reviewing", "labels": ["backend|core", "p1"], "pinned": False},
    )
    assert updated.status_code == 200

    pinned = client.post(f"/runs/pr_comment_run/issues/{issue_key}/pin")
    assert pinned.status_code == 200

    response = client.post(
        "/runs/pr_comment_run/exports/pr-comment",
        json={
            "include_annotations": True,
            "include_unpinned_issues": False,
            "max_issues": 5,
            "max_routes": 5,
            "max_regressions": 5,
            "regression_only": True,
        },
    )
    assert response.status_code == 200
    body = response.json()

    assert body["run_id"] == "pr_comment_run"
    assert body["content_type"] == "text/markdown"
    assert body["artifact_path"].endswith(".md")
    assert "/runs/pr_comment_run/artifacts/reports/" in body["artifact_path"]
    assert body["manifest_path"].endswith("/runs/pr_comment_run/artifacts/manifest.json")
    assert body.get("size_bytes", 0) > 0
    assert body["issue_count"] == 1
    assert body["pinned_issue_count"] == 1
    assert body["route_metric_count"] == 1
    assert body["sections"] == ["run", "summary", "top_issues", "route_metrics"]

    comment_text = body.get("markdown") or body.get("comment_body") or body.get("body")
    assert isinstance(comment_text, str), f"missing markdown body in response keys: {sorted(body)}"
    assert "triage | ready next step" in comment_text
    assert "backend|core, p1" in comment_text
    assert "status: reviewing" in comment_text
    assert "##" in comment_text

    repeat = client.post(
        "/runs/pr_comment_run/exports/pr-comment",
        json={
            "include_annotations": True,
            "include_unpinned_issues": False,
            "max_issues": 5,
            "max_routes": 5,
            "max_regressions": 5,
            "regression_only": True,
        },
    )
    assert repeat.status_code == 200

    manifest = store.read_artifact_manifest("pr_comment_run")
    report_entries = [
        item
        for item in manifest["artifacts"]
        if isinstance(item, dict) and item.get("kind") == "report" and item.get("path") == body["artifact_path"]
    ]
    assert len(report_entries) == 1
