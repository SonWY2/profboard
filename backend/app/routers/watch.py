from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.app.schemas import WatchSession, WatchStartRequest
from backend.app.services.watch import WatchManager
from backend.app.storage.run_store import RunStore

router = APIRouter(prefix="/watch", tags=["watch"])
store = RunStore()
watch_manager = WatchManager(store=store)


@router.post("/start", response_model=WatchSession)
def start_watch(req: WatchStartRequest):
    try:
        return watch_manager.start(req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{watch_id}", response_model=WatchSession)
def get_watch(watch_id: str):
    session = watch_manager.get(watch_id)
    if session is None:
        raise HTTPException(status_code=404, detail="watch session not found")
    return session


@router.post("/{watch_id}/scan", response_model=WatchSession)
def scan_watch(watch_id: str):
    try:
        session = watch_manager.scan(watch_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if session is None:
        raise HTTPException(status_code=404, detail="watch session not found")
    return session


@router.post("/{watch_id}/stop", response_model=WatchSession)
def stop_watch(watch_id: str):
    session = watch_manager.stop(watch_id)
    if session is None:
        raise HTTPException(status_code=404, detail="watch session not found")
    return session
