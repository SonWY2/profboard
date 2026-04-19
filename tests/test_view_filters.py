from backend.app.services.view_filters import (
    collect_line_memory_files,
    filter_compare_issue_deltas,
    filter_compare_symbol_deltas,
    filter_line_metrics,
    filter_memory_issues,
)


def test_collect_line_memory_files_includes_line_metrics_and_memory_issues():
    line_metrics = [
        {"file_path": "app/services.py", "line_no": 53, "leak_score": 0.2},
        {"file_path": "app/cache.py", "line_no": 16, "leak_score": 0.8},
    ]
    issues = [
        {"issue_kind": "alloc_spike", "target_ref": "app/services.py::build_embedding_batch"},
        {"issue_kind": "leak_risk", "target_ref": "app/cache.py:16"},
        {"issue_kind": "cpu_hotspot", "target_ref": "app/main.py::search_endpoint"},
    ]

    assert collect_line_memory_files(line_metrics, issues) == ["app/cache.py", "app/services.py"]


def test_filter_line_metrics_respects_file_filter_and_leak_toggle():
    line_metrics = [
        {"file_path": "app/services.py", "line_no": 53, "leak_score": 0.2, "alloc_mb": 64.0, "cpu_pct": 20.0, "wall_ms": 8.0},
        {"file_path": "app/services.py", "line_no": 64, "leak_score": 0.0, "alloc_mb": 12.0, "cpu_pct": 8.0, "wall_ms": 3.0},
        {"file_path": "app/cache.py", "line_no": 16, "leak_score": 0.8, "alloc_mb": 58.0, "cpu_pct": 2.0, "wall_ms": 2.0},
    ]

    assert [row["line_no"] for row in filter_line_metrics(line_metrics, selected_files=["app/services.py"])] == [53, 64]
    assert [row["line_no"] for row in filter_line_metrics(line_metrics, selected_files=["app/services.py"], leak_only=True)] == [53]
    assert [row["line_no"] for row in filter_line_metrics(line_metrics, leak_only=True)] == [53, 16]


def test_filter_memory_issues_respects_file_filter_and_leak_toggle():
    issues = [
        {"issue_kind": "alloc_spike", "target_ref": "app/services.py::build_embedding_batch", "score": 84.0},
        {"issue_kind": "leak_risk", "target_ref": "app/cache.py:16", "score": 88.0},
        {"issue_kind": "line_hotspot", "target_ref": "app/services.py:53", "score": 82.0},
        {"issue_kind": "cpu_hotspot", "target_ref": "app/main.py::search_endpoint", "score": 91.0},
    ]

    filtered = filter_memory_issues(issues, selected_files=["app/services.py"])
    assert [issue["issue_kind"] for issue in filtered] == ["alloc_spike", "line_hotspot"]

    leak_only = filter_memory_issues(issues, leak_only=True)
    assert [issue["issue_kind"] for issue in leak_only] == ["leak_risk"]

    leak_only_scoped = filter_memory_issues(issues, selected_files=["app/cache.py"], leak_only=True)
    assert [issue["issue_kind"] for issue in leak_only_scoped] == ["leak_risk"]


def test_filter_compare_rows_returns_only_regressions_when_requested():
    symbol_deltas = [
        {"symbol_name": "improved", "hot_score_delta": -2.0, "cpu_pct_delta": -1.0, "wall_ms_delta": -3.0, "alloc_mb_delta": -4.0},
        {"symbol_name": "regressed_hot", "hot_score_delta": 4.0, "cpu_pct_delta": -1.0, "wall_ms_delta": -3.0, "alloc_mb_delta": -4.0},
        {"symbol_name": "regressed_cpu", "hot_score_delta": -1.0, "cpu_pct_delta": 2.0, "wall_ms_delta": -3.0, "alloc_mb_delta": -4.0},
    ]
    issue_deltas = [
        {"issue_kind": "resolved", "base_score": 80.0, "target_score": 0.0, "score_delta": -80.0},
        {"issue_kind": "new_issue", "base_score": 0.0, "target_score": 75.0, "score_delta": 75.0},
        {"issue_kind": "unchanged", "base_score": 10.0, "target_score": 10.0, "score_delta": 0.0},
    ]

    assert [row["symbol_name"] for row in filter_compare_symbol_deltas(symbol_deltas)] == ["improved", "regressed_hot", "regressed_cpu"]
    assert [row["symbol_name"] for row in filter_compare_symbol_deltas(symbol_deltas, regression_only=True)] == ["regressed_hot", "regressed_cpu"]

    assert [row["issue_kind"] for row in filter_compare_issue_deltas(issue_deltas)] == ["resolved", "new_issue", "unchanged"]
    assert [row["issue_kind"] for row in filter_compare_issue_deltas(issue_deltas, regression_only=True)] == ["new_issue"]
