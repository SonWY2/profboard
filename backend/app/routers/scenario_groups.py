from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import ScenarioGroupRunRequest, ScenarioGroupRunResponse
from backend.app.services.aggregate_runs import reaggregate_scenario_group
from backend.app.services.scenario_group_runner import get_scenario_group, run_scenario_group
from backend.app.storage.run_store import RunStore

router = APIRouter(prefix="/scenario-groups", tags=["scenario-groups"])
store = RunStore()


@router.post("/run", response_model=ScenarioGroupRunResponse)
def run(req: ScenarioGroupRunRequest):
    try:
        return run_scenario_group(store, req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, TimeoutError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{group_id}")
def get(group_id: str):
    try:
        return get_scenario_group(store, group_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{group_id}/aggregate", response_model=ScenarioGroupRunResponse)
def aggregate(group_id: str):
    try:
        return reaggregate_scenario_group(store, group_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, TimeoutError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
