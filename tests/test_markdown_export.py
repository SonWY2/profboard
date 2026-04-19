from __future__ import annotations

from backend.app.services.issue_annotations import issue_key_from_issue, update_issue_annotation
from backend.app.services.markdown_export import export_markdown_report
from backend.app.storage.run_store import RunStore


def _seed_report_run(store: RunStore, run_id: str) -> tuple[dict[str, object], dict[str, object]]:
    pinned_issue = {
        "run_id": run_id,
        "issue_kind": "request_regression",
        "target_type": "route",
        "target_ref": "/v1/search",
        "score": 79.0,
        "severity": "high",
        "summary": "route regression",
        "evidence": {"route": "/v1/search", "p95_ms": 188.0},
    }
    unpinned_issue = {
        "run_id": run_id,
        "issue_kind": "cpu_hotspot",
        "target_type": "function",
        "target_ref": "app/services.py::search",
        "score": 66.0,
        "severity": "medium",
        "summary": "hot path",
        "evidence": {"cpu_pct": 18.0},
    }
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": "Annotated Run",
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
        issues=[pinned_issue, unpinned_issue],
    )
    return pinned_issue, unpinned_issue


def test_markdown_export_includes_annotations_and_report_artifact(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    pinned_issue, unpinned_issue = _seed_report_run(store, "report_run")
    issue_key = issue_key_from_issue(pinned_issue)

    update_issue_annotation(
        store,
        "report_run",
        issue_key,
        note="triage complete",
        status="investigating",
        labels=["backend", "p1"],
        pinned=True,
    )

    result = export_markdown_report(
        store,
        "report_run",
        include_annotations=True,
        include_unpinned_issues=False,
        max_issues=10,
    )

    assert result["run_id"] == "report_run"
    assert result["content_type"] == "text/markdown"
    assert result["issue_count"] == 1
    assert result["pinned_issue_count"] == 1
    assert result["route_metric_count"] == 1
    assert result["sections"] == ["run", "summary", "pinned_issues", "top_issues", "route_metrics", "artifacts"]
    assert result["artifact_path"].endswith("/runs/report_run/artifacts/reports/profboard-summary.md")
    assert result["compare_summary"] is None
    assert "## Pinned Issues" in result["markdown"]
    assert "triage complete" in result["markdown"]
    assert unpinned_issue["target_ref"] not in result["markdown"]

    manifest = store.read_artifact_manifest("report_run")
    assert manifest["manifest_version"] == 1
    assert any(item.get("kind") == "report" and item.get("path") == result["artifact_path"] for item in manifest["artifacts"])
    assert "normalized/issue_annotations.json" in manifest["normalized_files"]
    assert "normalized/route_metrics.json" in manifest["normalized_files"]


def test_markdown_export_escapes_annotation_text_and_keeps_a_single_report_entry(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    run_id = "report_escape_run"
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
            "label": "Escape Report",
            "created_at": "2026-04-18T10:00:00",
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": "abc1234",
            "baseline_of": None,
            "tools_used": ["mock_pyspy"],
        },
        summary={"cpu_total_pct": 96.8, "peak_alloc_mb": 168.0, "p95_ms": 188.0, "total_issues": 1},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        profile_samples=[
            {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint"], "value": 188.0, "unit": "ms", "route": "/v1/search"},
        ],
        issues=[issue],
    )
    issue_key = issue_key_from_issue(issue)

    update_issue_annotation(
        store,
        run_id,
        issue_key,
        note="triage | ready\nnext step",
        status="reviewing",
        labels=["backend|core", "p1"],
        pinned=True,
    )

    first = export_markdown_report(
        store,
        run_id,
        include_annotations=True,
        include_unpinned_issues=False,
        max_issues=5,
    )
    second = export_markdown_report(
        store,
        run_id,
        include_annotations=True,
        include_unpinned_issues=False,
        max_issues=5,
    )

    assert first["route_metric_count"] == 1
    assert first["sections"] == ["run", "summary", "pinned_issues", "top_issues", "route_metrics", "artifacts"]
    assert "triage \\| ready next step" in first["markdown"]
    assert "backend\\|core, p1" in first["markdown"]
    assert "## Route Metrics" in first["markdown"]
    assert second["artifact_path"] == first["artifact_path"]

    manifest = store.read_artifact_manifest(run_id)
    report_entries = [
        item
        for item in manifest["artifacts"]
        if isinstance(item, dict) and item.get("kind") == "report" and item.get("path") == first["artifact_path"]
    ]
    assert len(report_entries) == 1
