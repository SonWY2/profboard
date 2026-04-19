from __future__ import annotations

import shutil
import subprocess
import threading
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.adapters.registry import get_adapter
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.storage.run_store import RunStore


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ProfileSession:
    session_id: str
    run_id: str
    profiler: str
    pid: int
    status: str
    command: list[str]
    artifact_path: Path
    route: str | None = None
    method: str | None = None
    started_at: str | None = None
    stopped_at: str | None = None
    returncode: int | None = None
    error: str | None = None
    process: subprocess.Popen[str] | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "run_id": self.run_id,
            "profiler": self.profiler,
            "pid": self.pid,
            "status": self.status,
            "command": self.command,
            "artifact_path": str(self.artifact_path),
            "route": self.route,
            "method": self.method,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "returncode": self.returncode,
            "error": self.error,
        }


class ProfileSessionManager:
    def __init__(self, store: RunStore | None = None, ingest_service: ProfileIngestService | None = None) -> None:
        self.store = store or RunStore()
        self.ingest_service = ingest_service or ProfileIngestService(store=self.store)
        self.sessions: dict[str, ProfileSession] = {}
        self._lock = threading.Lock()

    def start_attach(
        self,
        *,
        profiler: str,
        pid: int,
        run_id: str | None = None,
        label: str | None = None,
        scenario: str | None = None,
        route: str | None = None,
        method: str | None = None,
        duration_seconds: int = 30,
        execute: bool = True,
    ) -> dict[str, Any]:
        adapter = get_adapter(profiler)
        if not adapter.supports_attach:
            raise ValueError(f"{adapter.name} does not support live attach in this MVP")

        run_id = run_id or f"{adapter.name.replace('-', '_')}_attach_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        plan = adapter.build_plan(pid=pid, output_dir=self.store.run_dir(run_id), duration_seconds=duration_seconds)
        plan.output_path.parent.mkdir(parents=True, exist_ok=True)
        session = ProfileSession(
            session_id=str(uuid.uuid4()),
            run_id=run_id,
            profiler=adapter.name,
            pid=pid,
            status="planned",
            command=plan.command,
            artifact_path=plan.output_path,
            route=route,
            method=method,
        )

        with self._lock:
            self.sessions[session.session_id] = session
        self._persist_session(session)

        if not execute:
            return session.as_dict()

        try:
            session.process = subprocess.Popen(
                plan.command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            session.status = "running"
            session.started_at = now_iso()
            self._persist_session(session)
            thread = threading.Thread(
                target=self._wait_and_ingest,
                kwargs={"session_id": session.session_id, "label": label, "scenario": scenario},
                daemon=True,
            )
            thread.start()
        except FileNotFoundError as exc:
            session.status = "failed"
            session.error = str(exc)
            session.stopped_at = now_iso()
            self._persist_session(session)
        except Exception as exc:
            session.status = "failed"
            session.error = str(exc)
            session.stopped_at = now_iso()
            self._persist_session(session)
        return session.as_dict()

    def get(self, session_id: str) -> dict[str, Any] | None:
        session = self.sessions.get(session_id)
        return session.as_dict() if session else None

    def stop(self, session_id: str) -> dict[str, Any] | None:
        session = self.sessions.get(session_id)
        if session is None:
            return None
        if session.process and session.process.poll() is None:
            session.process.terminate()
            try:
                session.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                session.process.kill()
            session.returncode = session.process.returncode
        session.status = "stopped"
        session.stopped_at = now_iso()
        self._persist_session(session)
        return session.as_dict()

    def _wait_and_ingest(self, *, session_id: str, label: str | None, scenario: str | None) -> None:
        session = self.sessions[session_id]
        assert session.process is not None
        stdout, stderr = session.process.communicate()
        session.returncode = session.process.returncode
        session.stopped_at = now_iso()
        if session.returncode != 0:
            session.status = "failed"
            session.error = (stderr or stdout or f"profiler exited with {session.returncode}")[-4000:]
            self._persist_session(session)
            return
        if not session.artifact_path.exists():
            session.status = "failed"
            session.error = f"profiler completed but artifact was not created: {session.artifact_path}"
            self._persist_session(session)
            return
        temp_dir: tempfile.TemporaryDirectory | None = None
        try:
            artifact_path = session.artifact_path
            austin_capture_path: Path | None = None
            if session.profiler == "austin":
                temp_dir = tempfile.TemporaryDirectory(prefix="profboard-austin-")
                artifact_path, austin_capture_path = self._convert_austin_artifact(session, Path(temp_dir.name))
                artifact_path = self._preserve_austin_converted_artifact(session.run_id, artifact_path)
            self.ingest_service.ingest(
                profiler=session.profiler,
                artifact_path=artifact_path,
                run_id=session.run_id,
                label=label or session.run_id,
                scenario=scenario or f"{session.profiler}_live_attach",
                target=f"pid:{session.pid}",
                route=session.route,
                method=session.method,
            )
            if austin_capture_path is not None:
                self._record_austin_capture(session.run_id, austin_capture_path, artifact_path)
            session.status = "completed"
        except Exception as exc:
            session.status = "failed"
            session.error = str(exc)
        finally:
            if temp_dir is not None:
                temp_dir.cleanup()
        self._persist_session(session)

    def _convert_austin_artifact(self, session: ProfileSession, temp_dir: Path) -> tuple[Path, Path]:
        converter = shutil.which("austin2speedscope")
        if converter is None:
            raise FileNotFoundError("austin2speedscope not found on PATH")

        converted_path = temp_dir / "profile.speedscope.json"
        try:
            result = subprocess.run(
                [converter, str(session.artifact_path), str(converted_path)],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or f"austin2speedscope exited with {result.returncode}").strip()
                raise RuntimeError(detail)
            if not converted_path.exists():
                raise FileNotFoundError(f"austin2speedscope did not create {converted_path}")
            return converted_path, session.artifact_path
        except Exception:
            raise

    def _preserve_austin_converted_artifact(self, run_id: str, converted_path: Path) -> Path:
        target = self.store.run_dir(run_id) / "artifacts" / "austin" / "profile.speedscope.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        if converted_path.resolve() != target.resolve():
            shutil.copy2(converted_path, target)
        return target

    def _record_austin_capture(self, run_id: str, raw_capture_path: Path, converted_path: Path) -> None:
        manifest = self.store.read_artifact_manifest(run_id)
        artifacts = [
            {
                "path": str(raw_capture_path),
                "kind": "raw",
                "profiler": "austin",
                "role": "capture",
                "content_type": "application/octet-stream",
                "size_bytes": raw_capture_path.stat().st_size if raw_capture_path.exists() else None,
            }
        ]
        seen_paths = {str(raw_capture_path)}
        for item in manifest.get("artifacts", []):
            if not isinstance(item, dict):
                continue
            path = item.get("path")
            if not isinstance(path, str) or path in seen_paths:
                continue
            artifacts.append(item)
            seen_paths.add(path)
        raw_metadata = manifest.get("raw_metadata")
        if not isinstance(raw_metadata, dict):
            raw_metadata = {}
        raw_metadata = {
            **raw_metadata,
            "source_profiler": "austin",
            "capture_path": str(raw_capture_path),
            "converted_path": str(converted_path),
        }
        self.store.write_artifact_manifest(
            run_id,
            {
                **manifest,
                "raw_artifact_path": str(raw_capture_path),
                "source_artifact_path": str(converted_path),
                "raw_metadata": raw_metadata,
                "artifacts": artifacts,
                "normalized_files": self.store.list_existing_normalized_files(run_id),
            },
        )

    def _persist_session(self, session: ProfileSession) -> None:
        self.store.write_json(session.run_id, f"sessions/{session.session_id}.json", session.as_dict())
