from __future__ import annotations

import json

import pytest

from backend.app.storage.run_store import RunStore


def test_run_store_defaults_and_safe_paths(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    run_dir = store.run_dir("demo_run")
    run_dir.mkdir(parents=True)
    (run_dir / "meta.json").write_text(
        json.dumps({"run_id": "demo_run", "label": "demo_run", "created_at": "2026-04-18T10:00:00"}),
        encoding="utf-8",
    )

    hidden = store.runs_dir / ".sessions"
    hidden.mkdir()

    assert store.list_run_ids() == ["demo_run"]
    assert store.read_normalized_list("demo_run", "route_metrics.json") == []
    assert store.read_normalized_dict("demo_run", "summary.json") == {}

    manifest = store.read_artifact_manifest("demo_run")
    assert manifest["manifest_version"] == 1
    assert manifest["artifacts"] == []
    assert manifest["normalized_files"] == []

    with pytest.raises(ValueError):
        store.run_dir("../oops")


def test_write_run_persists_optional_route_metrics(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    store.write_run(
        "written",
        meta={"run_id": "written", "label": "written", "created_at": "2026-04-18T10:00:00"},
        summary={"cpu_total_pct": 1.0, "peak_alloc_mb": 2.0, "p95_ms": 3.0, "total_issues": 0},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=[{"route": "/v1/search", "request_count": 1, "p95_ms": 42.0}],
        profile_samples=[],
        issues=[],
    )

    assert store.read_normalized_list("written", "route_metrics.json")[0]["route"] == "/v1/search"
