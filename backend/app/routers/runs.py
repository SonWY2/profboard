from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import DemoCreateRequest, IssueAnnotationUpdateRequest
from backend.app.services.issue_annotations import (
    delete_issue_annotation,
    list_annotated_issues,
    list_issue_annotations,
    set_issue_pinned,
    update_issue_annotation,
)
from backend.app.services.demo_data import build_demo_runs
from backend.app.services.git_diff import build_git_diff_summary
from backend.app.services.route_metrics import build_route_metrics
from backend.app.storage.run_store import RunStore

router = APIRouter()
store = RunStore()


@router.get("/runs")
def list_runs():
    return store.list_runs()


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return {
        "meta": store.read_json(run_id, "meta.json"),
        "summary": store.read_normalized_dict(run_id, "summary.json"),
        "issue_count": len(store.read_normalized_list(run_id, "issues.json")),
    }


@router.get("/runs/{run_id}/issues")
def get_run_issues(run_id: str, include_annotations: bool = False):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    issues = list_annotated_issues(store, run_id)
    if not include_annotations:
        return [{k: v for k, v in issue.items() if k != "annotation"} for issue in issues]
    return issues


@router.get("/runs/{run_id}/issue-annotations")
def get_run_issue_annotations(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return {"run_id": run_id, "annotations": list_issue_annotations(store, run_id)}


@router.put("/runs/{run_id}/issues/{issue_key}/annotation")
def put_run_issue_annotation(run_id: str, issue_key: str, req: IssueAnnotationUpdateRequest):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        return update_issue_annotation(
            store,
            run_id,
            issue_key,
            note=req.note,
            status=req.status,
            labels=req.labels,
            pinned=req.pinned,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/runs/{run_id}/issues/{issue_key}/annotation")
def delete_run_issue_annotation(run_id: str, issue_key: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        deleted = delete_issue_annotation(store, run_id, issue_key)
        return {"run_id": run_id, "issue_key": issue_key, "deleted": True, "annotation": deleted}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/runs/{run_id}/issues/{issue_key}/pin")
def pin_run_issue(run_id: str, issue_key: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        return set_issue_pinned(store, run_id, issue_key, True)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/runs/{run_id}/issues/{issue_key}/pin")
def unpin_run_issue(run_id: str, issue_key: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        return set_issue_pinned(store, run_id, issue_key, False)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/runs/{run_id}/summary")
def get_run_summary(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return store.read_normalized_dict(run_id, "summary.json")


@router.get("/runs/{run_id}/route-metrics")
def get_route_metrics(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    route_metrics = store.read_normalized_list(run_id, "route_metrics.json")
    if route_metrics:
        return route_metrics
    return build_route_metrics(
        store.read_normalized_list(run_id, "profile_samples.json"),
        store.read_normalized_list(run_id, "issues.json"),
    )


@router.get("/runs/{run_id}/artifacts/manifest")
def get_artifact_manifest(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return store.read_artifact_manifest(run_id)


@router.get("/runs/{run_id}/code-map")
def get_code_map(run_id: str, base_run_id: str | None = None, repo_root: str | None = None):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    git_diff = build_git_diff_summary(
        store,
        run_id,
        base_run_id=base_run_id,
        repo_root=repo_root,
        persist=base_run_id is None,
    )
    return {
        "symbols": store.read_normalized_list(run_id, "symbols.json"),
        "edges": store.read_normalized_list(run_id, "edges.json"),
        "symbol_metrics": store.read_normalized_list(run_id, "symbol_metrics.json"),
        "git_diff": git_diff.model_dump(),
    }


@router.get("/runs/{run_id}/git-diff")
def get_git_diff(run_id: str, base_run_id: str | None = None, repo_root: str | None = None):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    git_diff = build_git_diff_summary(
        store,
        run_id,
        base_run_id=base_run_id,
        repo_root=repo_root,
        persist=base_run_id is None,
    )
    return git_diff.model_dump()


@router.get("/runs/{run_id}/flame")
def get_flame(run_id: str, profile_kind: str = "cpu"):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    samples = store.read_normalized_list(run_id, "profile_samples.json")
    samples = [s for s in samples if s.get("profile_kind") == profile_kind]
    return {"profile_kind": profile_kind, "samples": samples}




@router.get("/runs/{run_id}/line-metrics")
def get_line_metrics(run_id: str):
    if not store.exists(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return store.read_normalized_list(run_id, "line_metrics.json")


@router.post("/runs/demo")
def create_demo_runs(req: DemoCreateRequest):
    created = build_demo_runs(store=store, overwrite=req.overwrite)
    return {"created": created}
