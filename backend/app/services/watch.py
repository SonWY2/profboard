from __future__ import annotations

import fnmatch
import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.schemas import ScenarioRunRequest, WatchScanResult, WatchSession, WatchStartRequest
from backend.app.services.scenario_runner import run_scenario
from backend.app.services.static_analyzer import StaticAnalyzer
from backend.app.storage.run_store import RunStore


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class WatchSessionState:
    watch_id: str
    status: str
    action: str
    paths: list[str]
    module_path: str | None
    ignore_globs: list[str]
    debounce_seconds: int
    label: str | None
    scenario_request: dict[str, Any] | None
    created_at: str
    updated_at: str
    last_scan_at: str | None = None
    last_trigger_at: str | None = None
    last_changed_paths: list[str] = field(default_factory=list)
    generated_run_ids: list[str] = field(default_factory=list)
    scan_count: int = 0
    trigger_count: int = 0
    last_error: str | None = None
    scan_result: dict[str, Any] | None = None
    snapshot: dict[str, str] = field(default_factory=dict, repr=False)
    pending_snapshot: dict[str, str] | None = field(default=None, repr=False)
    pending_changed_paths: list[str] = field(default_factory=list, repr=False)
    pending_detected_at: str | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "watch_id": self.watch_id,
            "status": self.status,
            "action": self.action,
            "paths": self.paths,
            "module_path": self.module_path,
            "ignore_globs": self.ignore_globs,
            "debounce_seconds": self.debounce_seconds,
            "label": self.label,
            "scenario_request": self.scenario_request,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_scan_at": self.last_scan_at,
            "last_trigger_at": self.last_trigger_at,
            "last_changed_paths": self.last_changed_paths,
            "generated_run_ids": self.generated_run_ids,
            "scan_count": self.scan_count,
            "trigger_count": self.trigger_count,
            "last_error": self.last_error,
            "scan_result": self.scan_result,
        }

    def to_record(self) -> dict[str, Any]:
        return {
            **self.as_dict(),
            "snapshot": self.snapshot,
            "pending_snapshot": self.pending_snapshot,
            "pending_changed_paths": self.pending_changed_paths,
            "pending_detected_at": self.pending_detected_at,
        }

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "WatchSessionState":
        return cls(
            watch_id=str(record.get("watch_id") or ""),
            status=str(record.get("status") or "active"),
            action=str(record.get("action") or "static"),
            paths=[str(path) for path in record.get("paths") or []],
            module_path=record.get("module_path") if isinstance(record.get("module_path"), str) else None,
            ignore_globs=[str(pattern) for pattern in record.get("ignore_globs") or []],
            debounce_seconds=int(record.get("debounce_seconds") or 0),
            label=record.get("label") if isinstance(record.get("label"), str) else None,
            scenario_request=record.get("scenario_request") if isinstance(record.get("scenario_request"), dict) else None,
            created_at=str(record.get("created_at") or now_iso()),
            updated_at=str(record.get("updated_at") or now_iso()),
            last_scan_at=record.get("last_scan_at") if isinstance(record.get("last_scan_at"), str) else None,
            last_trigger_at=record.get("last_trigger_at") if isinstance(record.get("last_trigger_at"), str) else None,
            last_changed_paths=[str(path) for path in record.get("last_changed_paths") or []],
            generated_run_ids=[str(run_id) for run_id in record.get("generated_run_ids") or []],
            scan_count=int(record.get("scan_count") or 0),
            trigger_count=int(record.get("trigger_count") or 0),
            last_error=record.get("last_error") if isinstance(record.get("last_error"), str) else None,
            scan_result=record.get("scan_result") if isinstance(record.get("scan_result"), dict) else None,
            snapshot={str(k): str(v) for k, v in (record.get("snapshot") or {}).items()} if isinstance(record.get("snapshot"), dict) else {},
            pending_snapshot={str(k): str(v) for k, v in (record.get("pending_snapshot") or {}).items()} if isinstance(record.get("pending_snapshot"), dict) else None,
            pending_changed_paths=[str(path) for path in record.get("pending_changed_paths") or []],
            pending_detected_at=record.get("pending_detected_at") if isinstance(record.get("pending_detected_at"), str) else None,
        )


class WatchManager:
    def __init__(self, store: RunStore | None = None) -> None:
        self.store = store or RunStore()
        self.sessions_dir = self.store.runs_dir / ".sessions" / "watch"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.sessions: dict[str, WatchSessionState] = {}
        self._lock = threading.Lock()

    def start(self, req: WatchStartRequest) -> dict[str, Any]:
        paths = _normalize_paths(req.paths)
        if req.module_path:
            module_path = str(Path(req.module_path).expanduser().resolve(strict=False))
            if module_path not in paths:
                paths.append(module_path)
        else:
            module_path = None

        if not paths and not module_path:
            raise ValueError("watch paths or module_path are required")
        if req.action in {"static", "both"} and not module_path:
            raise ValueError("module_path is required for static watch actions")
        if req.action in {"static", "both"} and module_path and not Path(module_path).exists():
            raise FileNotFoundError(f"module_path not found: {module_path}")
        if req.action in {"scenario", "both"} and req.scenario_request is None:
            raise ValueError("scenario_request is required for scenario watch actions")

        watch_id = req.watch_id or f"watch_{uuid.uuid4().hex[:8]}"
        _validate_watch_id(watch_id)
        if self.exists(watch_id):
            raise ValueError(f"watch session already exists: {watch_id}")

        created_at = now_iso()
        session = WatchSessionState(
            watch_id=watch_id,
            status="active",
            action=req.action,
            paths=_dedupe(paths),
            module_path=module_path,
            ignore_globs=_dedupe([str(pattern) for pattern in req.ignore_globs]),
            debounce_seconds=req.debounce_seconds,
            label=req.label,
            scenario_request=req.scenario_request.model_dump(by_alias=True) if req.scenario_request is not None else None,
            created_at=created_at,
            updated_at=created_at,
            snapshot=_snapshot(_dedupe(paths), req.ignore_globs, self.sessions_dir),
        )
        self._persist(session)
        with self._lock:
            self.sessions[watch_id] = session
        return session.as_dict()

    def get(self, watch_id: str) -> dict[str, Any] | None:
        session = self._load(watch_id)
        return session.as_dict() if session else None

    def stop(self, watch_id: str) -> dict[str, Any] | None:
        session = self._load(watch_id)
        if session is None:
            return None
        session.status = "stopped"
        session.updated_at = now_iso()
        session.scan_result = {
            "changed": False,
            "triggered": False,
            "changed_paths": [],
            "generated_run_ids": [],
            "trigger_actions": [],
            "reason": "stopped",
            "scanned_at": session.updated_at,
        }
        self._persist(session)
        with self._lock:
            self.sessions[watch_id] = session
        return session.as_dict()

    def scan(self, watch_id: str) -> dict[str, Any] | None:
        session = self._load(watch_id)
        if session is None:
            return None
        if session.status != "active":
            raise ValueError("watch session is stopped")

        now = now_iso()
        current_snapshot = _snapshot(session.paths, session.ignore_globs, self.sessions_dir)
        session.scan_count += 1
        session.last_scan_at = now
        session.updated_at = now

        base_changed_paths = _changed_paths(session.snapshot, current_snapshot)
        triggered = False
        trigger_actions: list[str] = []
        generated_run_ids: list[str] = []
        reason = "no change"

        if session.pending_snapshot is None:
            if base_changed_paths:
                session.pending_snapshot = current_snapshot
                session.pending_changed_paths = base_changed_paths
                session.pending_detected_at = now
                reason = "change detected"
                if session.debounce_seconds == 0:
                    trigger_paths = list(session.pending_changed_paths)
                    generated_run_ids, trigger_actions = self._trigger(session)
                    triggered = bool(trigger_actions)
                    reason = "triggered" if triggered else reason
                    session.snapshot = session.pending_snapshot or current_snapshot
                    session.pending_snapshot = None
                    session.pending_changed_paths = []
                    session.pending_detected_at = None
                    session.last_trigger_at = now if triggered else session.last_trigger_at
                    session.last_changed_paths = trigger_paths
                    session.trigger_count += len(trigger_actions)
                    session.generated_run_ids.extend(generated_run_ids)
                    session.last_error = None
        else:
            if current_snapshot == session.pending_snapshot:
                if _debounce_elapsed(session.pending_detected_at, now, session.debounce_seconds):
                    trigger_paths = list(session.pending_changed_paths or base_changed_paths)
                    generated_run_ids, trigger_actions = self._trigger(session)
                    triggered = bool(trigger_actions)
                    reason = "triggered" if triggered else "change detected"
                    session.snapshot = session.pending_snapshot
                    session.pending_snapshot = None
                    session.pending_changed_paths = []
                    session.pending_detected_at = None
                    session.last_trigger_at = now if triggered else session.last_trigger_at
                    session.last_changed_paths = trigger_paths
                    session.trigger_count += len(trigger_actions)
                    session.generated_run_ids.extend(generated_run_ids)
                    session.last_error = None
                else:
                    reason = "debouncing"
            elif base_changed_paths:
                session.pending_snapshot = current_snapshot
                session.pending_changed_paths = base_changed_paths
                session.pending_detected_at = now
                reason = "change updated"
            else:
                session.pending_snapshot = None
                session.pending_changed_paths = []
                session.pending_detected_at = None
                reason = "reverted"

        changed_paths = session.last_changed_paths if triggered else base_changed_paths or session.pending_changed_paths
        session.scan_result = {
            "changed": bool(changed_paths),
            "triggered": triggered,
            "changed_paths": changed_paths,
            "generated_run_ids": generated_run_ids,
            "trigger_actions": trigger_actions,
            "reason": reason,
            "scanned_at": now,
        }
        self._persist(session)
        with self._lock:
            self.sessions[watch_id] = session
        return session.as_dict()

    def exists(self, watch_id: str) -> bool:
        try:
            _validate_watch_id(watch_id)
        except ValueError:
            return False
        return (self.sessions_dir / f"{watch_id}.json").exists()

    def _load(self, watch_id: str) -> WatchSessionState | None:
        with self._lock:
            cached = self.sessions.get(watch_id)
        if cached is not None:
            return cached
        path = self.sessions_dir / f"{watch_id}.json"
        if not path.exists():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            return None
        session = WatchSessionState.from_record(record)
        with self._lock:
            self.sessions[watch_id] = session
        return session

    def _persist(self, session: WatchSessionState) -> None:
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        path = self.sessions_dir / f"{session.watch_id}.json"
        payload = session.to_record()
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _trigger(self, session: WatchSessionState) -> tuple[list[str], list[str]]:
        run_ids: list[str] = []
        actions: list[str] = []
        try:
            if session.action in {"static", "both"}:
                if not session.module_path:
                    raise ValueError("module_path is required for static watch actions")
                static_run_id = f"{session.watch_id}_static_{uuid.uuid4().hex[:8]}"
                payload = StaticAnalyzer().analyze(session.module_path, run_id=static_run_id)
                self.store.write_run(
                    static_run_id,
                    meta=payload["meta"],
                    summary=payload["summary"],
                    symbols=payload["symbols"],
                    edges=payload["edges"],
                    symbol_metrics=payload["symbol_metrics"],
                    line_metrics=payload["line_metrics"],
                    profile_samples=payload["profile_samples"],
                    issues=payload["issues"],
                )
                run_ids.append(static_run_id)
                actions.append("static")

            if session.action in {"scenario", "both"}:
                if session.scenario_request is None:
                    raise ValueError("scenario_request is required for scenario watch actions")
                scenario_req = ScenarioRunRequest.model_validate(session.scenario_request)
                scenario_result = run_scenario(self.store, scenario_req)
                run_ids.append(str(scenario_result["run_id"]))
                actions.append("scenario")
        except Exception as exc:
            session.status = "failed"
            session.last_error = str(exc)
            session.updated_at = now_iso()
            self._persist(session)
            raise
        session.status = "active"
        session.updated_at = now_iso()
        return run_ids, actions


def _normalize_paths(paths: list[str]) -> list[str]:
    normalized: list[str] = []
    for path in paths:
        candidate = str(Path(path).expanduser().resolve(strict=False))
        if candidate not in normalized:
            normalized.append(candidate)
    return normalized


def _dedupe(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _snapshot(paths: list[str], ignore_globs: list[str], session_dir: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for raw_path in paths:
        path = Path(raw_path)
        if path.exists():
            if path.is_file():
                _add_snapshot_entry(snapshot, path, ignore_globs, session_dir)
            else:
                for candidate in sorted(p for p in path.rglob("*") if p.is_file()):
                    _add_snapshot_entry(snapshot, candidate, ignore_globs, session_dir)
        else:
            snapshot[str(path.resolve(strict=False))] = "__missing__"
    return snapshot


def _add_snapshot_entry(snapshot: dict[str, str], path: Path, ignore_globs: list[str], session_dir: Path) -> None:
    resolved = path.resolve(strict=False)
    if _ignored(resolved, ignore_globs, session_dir):
        return
    try:
        digest = hashlib.sha1(resolved.read_bytes()).hexdigest()
    except Exception:
        digest = f"unreadable:{resolved.stat().st_mtime_ns if resolved.exists() else 0}:{resolved.stat().st_size if resolved.exists() else 0}"
    snapshot[str(resolved)] = digest


def _ignored(path: Path, ignore_globs: list[str], session_dir: Path) -> bool:
    try:
        if path.is_relative_to(session_dir):
            return True
    except ValueError:
        pass
    normalized = path.as_posix()
    name = path.name
    return any(
        fnmatch.fnmatch(normalized, pattern)
        or fnmatch.fnmatch(name, pattern)
        or fnmatch.fnmatch(path.as_posix().lstrip("/"), pattern)
        for pattern in ignore_globs
    )


def _changed_paths(previous: dict[str, str], current: dict[str, str]) -> list[str]:
    changed = sorted({path for path, digest in current.items() if previous.get(path) != digest} | {path for path in previous if path not in current})
    return changed


def _debounce_elapsed(started_at: str | None, now: str, debounce_seconds: int) -> bool:
    if started_at is None:
        return False
    started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    current = datetime.fromisoformat(now.replace("Z", "+00:00"))
    return (current - started).total_seconds() >= debounce_seconds


def _validate_watch_id(watch_id: str) -> None:
    path = Path(watch_id)
    if (
        not watch_id
        or path.is_absolute()
        or len(path.parts) != 1
        or path.parts[0] in {".", ".."}
        or path.parts[0].startswith(".")
    ):
        raise ValueError(f"unsafe watch id: {watch_id!r}")
