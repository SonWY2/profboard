from __future__ import annotations

from backend.app.services.issue_annotations import (
    delete_issue_annotation,
    issue_key_from_issue,
    list_annotated_issues,
    list_issue_annotations,
    load_issue_annotations,
    set_issue_pinned,
    update_issue_annotation,
)
from backend.app.storage.run_store import RunStore


def _seed_run(store: RunStore, run_id: str) -> dict[str, object]:
    issue = {
        "run_id": run_id,
        "issue_kind": "request_regression",
        "target_type": "route",
        "target_ref": "/v1/search",
        "score": 79.0,
        "severity": "high",
        "summary": "route regression",
        "evidence": {"p95_ms": 188.0},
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
        summary={"cpu_total_pct": 96.8, "peak_alloc_mb": 168.0, "p95_ms": 188.0, "total_issues": 1},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=[],
        profile_samples=[],
        issues=[issue],
    )
    return issue


def test_issue_annotation_crud_and_pin_toggle(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    issue = _seed_run(store, "annotated_run")
    issue_key = issue_key_from_issue(issue)

    assert load_issue_annotations(store, "annotated_run") == {}
    assert list_issue_annotations(store, "annotated_run") == []

    created = update_issue_annotation(
        store,
        "annotated_run",
        issue_key,
        note="triage later",
        status="investigating",
        labels=["backend", "p1"],
        pinned=False,
    )
    assert created["issue_key"] == issue_key
    assert created["issue_kind"] == "request_regression"
    assert created["target_type"] == "route"
    assert created["target_ref"] == "/v1/search"
    assert created["note"] == "triage later"
    assert created["status"] == "investigating"
    assert created["labels"] == ["backend", "p1"]
    assert created["pinned"] is False
    assert created["created_at"]
    assert created["updated_at"]

    annotated = list_annotated_issues(store, "annotated_run")
    assert annotated == [
        {
            "run_id": "annotated_run",
            "issue_kind": "request_regression",
            "target_type": "route",
            "target_ref": "/v1/search",
            "score": 79.0,
            "severity": "high",
            "summary": "route regression",
            "evidence": {"p95_ms": 188.0},
            "issue_key": issue_key,
            "pinned": False,
            "annotation": created,
        }
    ]

    pinned = set_issue_pinned(store, "annotated_run", issue_key, True)
    assert pinned["issue_key"] == issue_key
    assert pinned["pinned"] is True
    assert pinned["note"] == "triage later"
    assert pinned["status"] == "investigating"
    assert pinned["labels"] == ["backend", "p1"]
    assert pinned["created_at"] == created["created_at"]

    annotations = list_issue_annotations(store, "annotated_run")
    assert annotations == [pinned]
    assert load_issue_annotations(store, "annotated_run")[issue_key]["pinned"] is True

    unpinned = set_issue_pinned(store, "annotated_run", issue_key, False)
    assert unpinned["issue_key"] == issue_key
    assert unpinned["pinned"] is False
    assert unpinned["created_at"] == created["created_at"]

    deleted = delete_issue_annotation(store, "annotated_run", issue_key)
    assert deleted["issue_key"] == issue_key
    assert deleted["note"] == "triage later"
    assert load_issue_annotations(store, "annotated_run") == {}
    assert list_annotated_issues(store, "annotated_run")[0]["annotation"] is None
    assert list_annotated_issues(store, "annotated_run")[0]["pinned"] is False
