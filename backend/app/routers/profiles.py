from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException

from backend.app.adapters.registry import list_adapters
from backend.app.schemas import LiveAttachRequest, MemrayRunRequest, MemrayRunResponse, ProfileIngestRequest
from backend.app.services.memray_profile_runner import run_memray_once
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.services.profile_sessions import ProfileSessionManager
from backend.app.storage.run_store import RunStore

router = APIRouter(prefix="/profiles", tags=["profiles"])
store = RunStore()
ingest_service = ProfileIngestService(store=store)
session_manager = ProfileSessionManager(store=store, ingest_service=ingest_service)


@router.get("/adapters")
def adapters():
    return list_adapters()


@router.post("/ingest")
def ingest_profile(req: ProfileIngestRequest):
    try:
        return ingest_service.ingest(
            profiler=req.profiler,
            artifact_path=req.artifact_path,
            run_id=req.run_id,
            label=req.label,
            scenario=req.scenario,
            target=req.target,
            route=req.route,
            method=req.method,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/attach")
def attach_profile(req: LiveAttachRequest):
    try:
        return session_manager.start_attach(
            profiler=req.profiler,
            pid=req.pid,
            run_id=req.run_id,
            label=req.label,
            scenario=req.scenario,
            route=req.route,
            method=req.method,
            duration_seconds=req.duration_seconds,
            execute=req.execute,
        )
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/memray/run", response_model=MemrayRunResponse)
def run_memray_profile(req: MemrayRunRequest):
    try:
        return run_memray_once(
            store=store,
            command=req.command,
            project_root=Path(req.project_root or "."),
            cwd=Path(req.cwd) if req.cwd is not None else None,
            run_id=req.run_id,
            label=req.label,
            scenario=req.scenario,
            target=req.target,
            route=req.route,
            method=req.method,
            generate_flamegraph=req.generate_flamegraph,
            native=req.native,
            follow_fork=req.follow_fork,
            trace_python_allocators=req.trace_python_allocators,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return session


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str):
    session = session_manager.stop(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return session
