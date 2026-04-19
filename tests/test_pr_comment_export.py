from __future__ import annotations

from backend.app.services.issue_annotations import issue_key_from_issue, update_issue_annotation
from backend.app.services.pr_comment_summary import export_pr_comment_summary
from backend.app.storage.run_store import RunStore


def _seed_pr_comment_run(
    store: RunStore,
    run_id: str,
    *,
    created_at: str,
    baseline_of: str | None = None,
    p95_ms: float,
    hot_score: float,
    issue_score: float,
) -> dict[str, object]:
    issue = {
        "run_id": run_id,
        "issue_kind": "request_regression",
        "target_type": "route",
        "target_ref": "/v1/search",
        "score": issue_score,
        "severity": "high",
        "summary": "search route p95 increased",
        "evidence": {"p95_ms": p95_ms},
    }
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": created_at,
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": run_id,
            "baseline_of": baseline_of,
            "tools_used": ["mock_pyspy"],
        },
        summary={"cpu_total_pct": 80.0, "peak_alloc_mb": 120.0, "p95_ms": p95_ms, "total_issues": 1},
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
        route_metrics=[
            {
                "route": "/v1/search",
                "method": "GET",
                "request_count": 5,
                "p50_ms": 90.0,
                "p95_ms": p95_ms,
                "p99_ms": p95_ms,
                "max_ms": p95_ms,
                "cpu_pct": 80.0,
                "wall_ms": p95_ms,
                "alloc_mb": 16.0,
                "sample_count": 5,
                "error_count": 0,
                "issue_count": 1,
                "hot_score": hot_score,
                "source_profiler": "mock_pyspy",
                "scenario": "search_smoke",
            }
        ],
        profile_samples=[],
        issues=[issue],
    )
    return issue


def test_pr_comment_export_writes_short_report_and_manifest_entry(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    _seed_pr_comment_run(
        store,
        "base",
        created_at="2026-04-18T09:00:00",
        p95_ms=120.0,
        hot_score=30.0,
        issue_score=50.0,
    )
    target_issue = _seed_pr_comment_run(
        store,
        "target",
        created_at="2026-04-18T10:00:00",
        baseline_of="base",
        p95_ms=188.0,
        hot_score=75.0,
        issue_score=88.0,
    )
    issue_key = issue_key_from_issue(target_issue)
    update_issue_annotation(
        store,
        "target",
        issue_key,
        note="block merge until checked",
        status="investigating",
        labels=["backend"],
        pinned=True,
    )

    store.write_artifact_manifest(
        "target",
        {
            "profiler": "mock_pyspy",
            "raw_artifact_path": "/tmp/raw/profile.json",
            "source_artifact_path": "/tmp/source/profile.json",
            "raw_metadata": {"artifact_path": "/tmp/source/profile.json"},
        },
    )

    result = export_pr_comment_summary(
        store,
        "target",
        max_issues=2,
        max_routes=2,
        max_regressions=2,
        regression_only=True,
    )

    assert result["artifact_path"].endswith("/runs/target/artifacts/reports/profboard-pr-comment.md")
    assert result["compare_summary"] == {
        "cpu_total_delta_pct": 0.0,
        "alloc_peak_delta_mb": 0.0,
        "p95_delta_ms": 68.0,
        "issue_count_delta": 0.0,
    }
    assert result["sections"] == ["run", "summary", "baseline_compare", "top_regressions", "top_issues", "route_metrics"]
    assert "### Baseline Compare" in result["markdown"]
    assert "### Top Regressions" in result["markdown"]
    assert "block merge until checked" in result["markdown"]
    assert "/v1/search" in result["markdown"]

    manifest = store.read_artifact_manifest("target")
    assert manifest["raw_artifact_path"] == "/tmp/raw/profile.json"
    assert any(
        item.get("kind") == "report"
        and item.get("role") == "pr_comment_export"
        and item.get("content_type") == "text/markdown"
        and item.get("path") == result["artifact_path"]
        for item in manifest["artifacts"]
    )
