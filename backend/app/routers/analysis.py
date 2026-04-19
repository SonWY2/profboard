from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import StaticAnalyzeRequest
from backend.app.services.baselines import resolve_baseline_for_compare
from backend.app.services.compare import compare_runs
from backend.app.services.static_analyzer import StaticAnalyzer
from backend.app.storage.run_store import RunStore

router = APIRouter()
store = RunStore()


@router.get("/baselines/select")
def select_baseline(target_run_id: str, base_run_id: str | None = None):
    if not store.exists(target_run_id):
        raise HTTPException(status_code=404, detail="target run not found")
    selection = resolve_baseline_for_compare(store, target_run_id=target_run_id, base_run_id=base_run_id)
    return selection.model_dump()


@router.get("/compare")
def compare(target_run_id: str, base_run_id: str | None = None):
    if not store.exists(target_run_id):
        raise HTTPException(status_code=404, detail="target run not found")
    if base_run_id is not None and not store.exists(base_run_id):
        raise HTTPException(status_code=404, detail="base run not found")

    selection = resolve_baseline_for_compare(store, target_run_id=target_run_id, base_run_id=base_run_id)
    if not selection.selected or not selection.base_run_id:
        raise HTTPException(status_code=404, detail=selection.model_dump())
    base_run_id = selection.base_run_id

    base_summary = store.read_json(base_run_id, "normalized/summary.json")
    target_summary = store.read_json(target_run_id, "normalized/summary.json")
    base_symbol_metrics = store.read_json(base_run_id, "normalized/symbol_metrics.json")
    target_symbol_metrics = store.read_json(target_run_id, "normalized/symbol_metrics.json")
    base_issues = store.read_json(base_run_id, "normalized/issues.json")
    target_issues = store.read_json(target_run_id, "normalized/issues.json")
    target_symbols = store.read_json(target_run_id, "normalized/symbols.json")

    result = compare_runs(
        base_summary=base_summary,
        target_summary=target_summary,
        base_symbol_metrics=base_symbol_metrics,
        target_symbol_metrics=target_symbol_metrics,
        base_issues=base_issues,
        target_issues=target_issues,
        symbols=target_symbols,
    )
    return {
        "base_run_id": base_run_id,
        "target_run_id": target_run_id,
        "baseline_selection": selection.model_dump(),
        **result,
    }


@router.post("/analyze/static")
def analyze_static(req: StaticAnalyzeRequest):
    analyzer = StaticAnalyzer()
    payload = analyzer.analyze(req.module_path, run_id=req.run_id)
    run_id = payload["meta"]["run_id"]
    store.write_run(
        run_id,
        meta=payload["meta"],
        summary=payload["summary"],
        symbols=payload["symbols"],
        edges=payload["edges"],
        symbol_metrics=payload["symbol_metrics"],
        line_metrics=payload["line_metrics"],
        profile_samples=payload["profile_samples"],
        issues=payload["issues"],
    )
    return {
        "run_id": run_id,
        "status": "created",
        "symbol_count": len(payload["symbols"]),
        "edge_count": len(payload["edges"]),
        "issue_count": len(payload["issues"]),
    }
