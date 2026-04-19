from backend.app.services.route_metrics import build_route_metrics, summarize_route_metrics


def test_build_route_metrics_from_route_samples():
    samples = [
        {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint"], "value": 10, "unit": "samples"},
        {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint"], "value": 20, "unit": "samples"},
        {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint"], "value": 40, "unit": "ms"},
        {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint"], "value": 80, "unit": "ms"},
        {"profile_kind": "alloc", "stack": ["request:/v1/search", "search_endpoint"], "value": 5, "unit": "mb"},
    ]
    issues = [
        {
            "issue_kind": "request_regression",
            "target_type": "route",
            "target_ref": "/v1/search",
            "score": 79.0,
            "evidence": {"route": "/v1/search"},
        }
    ]

    metrics = build_route_metrics(samples, issues, scenario="search_smoke", source_profiler="pyinstrument")

    assert len(metrics) == 1
    metric = metrics[0]
    assert metric["route"] == "/v1/search"
    assert metric["request_count"] == 2
    assert metric["p50_ms"] == 60.0
    assert metric["p95_ms"] == 78.0
    assert metric["p99_ms"] == 79.6
    assert metric["max_ms"] == 80.0
    assert metric["cpu_pct"] == 100.0
    assert metric["alloc_mb"] == 5.0
    assert metric["sample_count"] == 5
    assert metric["error_count"] == 1
    assert metric["issue_count"] == 1
    assert metric["hot_score"] == 43.11
    assert metric["scenario"] == "search_smoke"
    assert metric["source_profiler"] == "pyinstrument"

    summary = summarize_route_metrics(metrics)
    assert summary["route_p95_ms"] == 78.0
