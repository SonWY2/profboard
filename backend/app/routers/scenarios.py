from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import ScenarioRunRequest
from backend.app.services.scenario_runner import run_scenario
from backend.app.storage.run_store import RunStore

router = APIRouter(prefix="/scenarios", tags=["scenarios"])
store = RunStore()


@router.post("/run")
def run(req: ScenarioRunRequest):
    try:
        return run_scenario(store, req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/replay")
def replay(req: ScenarioRunRequest):
    try:
        return run_scenario(store, req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
