from backend.app.services.compare import compare_runs
from backend.app.services.issue_annotations import issue_key_from_fields


def test_compare_runs_basic():
    result = compare_runs(
        base_summary={"cpu_total_pct": 70, "peak_alloc_mb": 50, "p95_ms": 120, "total_issues": 2},
        target_summary={"cpu_total_pct": 82, "peak_alloc_mb": 80, "p95_ms": 160, "total_issues": 4},
        base_symbol_metrics=[{"symbol_id": "a", "cpu_pct": 10, "wall_ms": 20, "alloc_mb": 2, "hot_score": 30}],
        target_symbol_metrics=[{"symbol_id": "a", "cpu_pct": 20, "wall_ms": 45, "alloc_mb": 3, "hot_score": 65}],
        base_issues=[{"issue_kind": "cpu_hotspot", "target_ref": "a", "score": 50}],
        target_issues=[{"issue_kind": "cpu_hotspot", "target_ref": "a", "score": 90}],
        symbols=[{"symbol_id": "a", "qualname": "module::a"}],
    )
    assert set(result) == {"summary", "symbol_deltas", "issue_deltas"}
    assert result["summary"] == {
        "cpu_total_delta_pct": 12.0,
        "alloc_peak_delta_mb": 30.0,
        "p95_delta_ms": 40.0,
        "issue_count_delta": 2.0,
    }
    assert len(result["symbol_deltas"]) == 1
    assert result["summary"]["cpu_total_delta_pct"] == 12
    assert result["symbol_deltas"][0]["hot_score_delta"] == 35


def test_compare_runs_uses_fallback_issue_key_when_missing_and_ignores_annotations():
    expected_key = issue_key_from_fields(
        issue_kind="request_regression",
        target_type="route",
        target_ref="/v1/search",
    )
    result = compare_runs(
        base_summary={"cpu_total_pct": 70, "peak_alloc_mb": 50, "p95_ms": 120, "total_issues": 1},
        target_summary={"cpu_total_pct": 82, "peak_alloc_mb": 80, "p95_ms": 160, "total_issues": 1},
        base_symbol_metrics=[],
        target_symbol_metrics=[],
        base_issues=[
            {
                "issue_kind": "request_regression",
                "target_type": "route",
                "target_ref": "/v1/search",
                "score": 50,
                "annotation": {"note": "baseline triage"},
            }
        ],
        target_issues=[
            {
                "issue_kind": "request_regression",
                "target_type": "route",
                "target_ref": "/v1/search",
                "score": 90,
                "annotation": {"note": "target triage"},
            }
        ],
        symbols=[],
    )

    assert result["issue_deltas"] == [
        {
            "issue_key": expected_key,
            "issue_kind": "request_regression",
            "target_type": "route",
            "target_ref": "/v1/search",
            "base_score": 50.0,
            "target_score": 90.0,
            "score_delta": 40.0,
        }
    ]
