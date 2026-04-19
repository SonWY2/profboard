from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import CIImportRequest, CIImportResponse
from backend.app.services.ci_import import CIImportService
from backend.app.storage.run_store import RunStore

router = APIRouter(prefix="/ci", tags=["ci"])
store = RunStore()
ci_import_service = CIImportService(store=store)


@router.post("/import", response_model=CIImportResponse)
def import_ci_run(req: CIImportRequest):
    try:
        return ci_import_service.import_run(req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
