from __future__ import annotations

import os
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.storage.run_store import RunStore


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def run_memray_once(
    *,
    store: RunStore,
    command: str | list[str],
    project_root: Path,
    cwd: Path | None = None,
    run_id: str | None = None,
    label: str | None = None,
    scenario: str | None = None,
    target: str | None = None,
    route: str | None = None,
    method: str | None = None,
    generate_flamegraph: bool = True,
    native: bool = False,
    follow_fork: bool = False,
    trace_python_allocators: bool = False,
    ingest_service: ProfileIngestService | None = None,
    command_runner: CommandRunner | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    command_args = shlex.split(command) if isinstance(command, str) else list(command)
    if not command_args:
        raise ValueError("command is required")
    command_text = command if isinstance(command, str) else " ".join(command_args)

    project_root = project_root.expanduser().resolve()
    resolved_cwd = _resolve_cwd(project_root=project_root, cwd=cwd)

    run_id = run_id or f"memray_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    artifact_root = store.run_dir(run_id)

    capture_path = artifact_root / "artifacts" / "memray" / "memray.bin"
    capture_path.parent.mkdir(parents=True, exist_ok=True)
    stats_path = artifact_root / "artifacts" / "memray" / "memray.stats.json"
    flamegraph_path = artifact_root / "artifacts" / "memray" / "flamegraph.html"
    run_command = ["memray", "run", "-o", str(capture_path)]
    if native:
        run_command.append("--native")
    if follow_fork:
        run_command.append("--follow-fork")
    if trace_python_allocators:
        run_command.append("--trace-python-allocators")
    run_command.extend(command_args)
    stats_command = ["memray", "stats", "--json", "-f", "-o", str(stats_path), str(capture_path)]
    flamegraph_command = ["memray", "flamegraph", "-f", "-o", str(flamegraph_path), str(capture_path)] if generate_flamegraph else None

    runner = command_runner or subprocess.run
    runner_env = dict(env) if env is not None else os.environ.copy()

    failure_error: str | None = None
    failure_stage: str | None = None
    failure_result: subprocess.CompletedProcess[str] | None = None

    completed = _run_command(
        runner,
        run_command,
        cwd=str(resolved_cwd),
        env=runner_env,
        capture_output=True,
        text=True,
    )
    failure_error = _command_failure("memray run", completed)
    if failure_error is not None:
        failure_stage = "memray run"
        failure_result = completed
    if not capture_path.exists():
        capture_error = (
            "memray capture completed but the raw artifact was not created: "
            f"{capture_path}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
        if failure_error is None:
            failure_error = capture_error
            failure_stage = "memray run"
            failure_result = subprocess.CompletedProcess(
                args=run_command,
                returncode=1,
                stdout=completed.stdout,
                stderr=capture_error,
            )
    if capture_path.exists():
        stats_completed = _run_command(
            runner,
            stats_command,
            cwd=str(resolved_cwd),
            env=runner_env,
            capture_output=True,
            text=True,
        )
    else:
        stats_completed = subprocess.CompletedProcess(
            args=stats_command,
            returncode=1,
            stdout="",
            stderr=f"memray capture not found: {capture_path}",
        )
    stats_failure_error = _command_failure("memray stats", stats_completed)
    if stats_failure_error is not None and failure_error is None:
        failure_error = stats_failure_error
        failure_stage = "memray stats"
        failure_result = stats_completed
    if not stats_path.exists():
        stats_path.write_text("{}", encoding="utf-8")
        if stats_failure_error is None and failure_error is None:
            failure_error = (
                "memray stats completed but the JSON artifact was not created: "
                f"{stats_path}\nstdout:\n{stats_completed.stdout}\nstderr:\n{stats_completed.stderr}"
            )
            failure_stage = "memray stats"
            failure_result = subprocess.CompletedProcess(
                args=stats_command,
                returncode=1,
                stdout=stats_completed.stdout,
                stderr=failure_error,
            )

    flamegraph_completed: subprocess.CompletedProcess[str] | None = None
    if flamegraph_command is not None:
        if capture_path.exists():
            flamegraph_completed = _run_command(
                runner,
                flamegraph_command,
                cwd=str(resolved_cwd),
                env=runner_env,
                capture_output=True,
                text=True,
            )
        else:
            flamegraph_completed = subprocess.CompletedProcess(
                args=flamegraph_command,
                returncode=1,
                stdout="",
                stderr=f"memray capture not found: {capture_path}",
            )
        flamegraph_failure_error = _command_failure("memray flamegraph", flamegraph_completed)
        if flamegraph_failure_error is not None and failure_error is None:
            failure_error = flamegraph_failure_error
            failure_stage = "memray flamegraph"
            failure_result = flamegraph_completed
        if flamegraph_completed.returncode == 0 and not flamegraph_path.exists():
            flamegraph_failure_error = (
                "memray flamegraph completed but the HTML artifact was not created: "
                f"{flamegraph_path}\nstdout:\n{flamegraph_completed.stdout}\nstderr:\n{flamegraph_completed.stderr}"
            )
            if failure_error is None:
                failure_error = flamegraph_failure_error
                failure_stage = "memray flamegraph"
                failure_result = subprocess.CompletedProcess(
                    args=flamegraph_command,
                    returncode=1,
                    stdout=flamegraph_completed.stdout,
                    stderr=flamegraph_failure_error,
                )

    ingest = ingest_service or ProfileIngestService(store=store)
    additional_artifacts = [
        _artifact_entry(capture_path, kind="raw", role="capture"),
    ]
    if flamegraph_command is not None and flamegraph_path.exists():
        additional_artifacts.append(_artifact_entry(flamegraph_path, kind="derived", role="flamegraph"))

    ingest_result = ingest.ingest(
        profiler="memray",
        artifact_path=stats_path,
        run_id=run_id,
        label=label,
        scenario=scenario,
        target=target or command_text,
        route=route,
        method=method,
        additional_artifacts=additional_artifacts,
    )

    manifest_path = store.run_dir(run_id) / "artifacts" / "manifest.json"
    _append_tools_used(store, run_id, "memray_profile_runner")
    _patch_memray_manifest(
        store,
        run_id,
        command=command_text,
        command_args=command_args,
        project_root=project_root,
        cwd=resolved_cwd,
        capture_path=capture_path,
        stats_path=stats_path,
        flamegraph_path=flamegraph_path if flamegraph_command is not None else None,
        run_command=run_command,
        stats_command=stats_command,
        flamegraph_command=flamegraph_command,
        command_returncode=completed.returncode,
        stats_returncode=stats_completed.returncode,
        flamegraph_returncode=flamegraph_completed.returncode if flamegraph_completed is not None else None,
        failure_stage=failure_stage,
        failure_error=failure_error,
    )

    workflow_failed = (
        completed.returncode != 0
        or stats_completed.returncode != 0
        or (flamegraph_completed is not None and flamegraph_completed.returncode != 0)
        or not capture_path.exists()
        or not stats_path.exists()
        or (flamegraph_command is not None and not flamegraph_path.exists())
    )
    if workflow_failed:
        _set_run_status(store, run_id, "failed")
    result_source = failure_result or completed

    return {
        "run_id": run_id,
        "status": "failed" if workflow_failed else "created",
        "profiler": "memray",
        "artifact_path": ingest_result["artifact_path"],
        "capture_path": str(capture_path),
        "stats_path": ingest_result["artifact_path"],
        "flamegraph_path": str(flamegraph_path) if flamegraph_command is not None else None,
        "manifest_path": str(manifest_path),
        "command": run_command,
        "stats_command": stats_command,
        "flamegraph_command": flamegraph_command,
        "returncode": _workflow_returncode(
            completed.returncode,
            stats_completed.returncode,
            flamegraph_completed.returncode if flamegraph_completed is not None else None,
        ),
        "stats_returncode": stats_completed.returncode,
        "flamegraph_returncode": flamegraph_completed.returncode if flamegraph_completed is not None else None,
        "stdout": result_source.stdout,
        "stderr": _merge_error_text(result_source.stderr, failure_error) if failure_error is not None else result_source.stderr,
        "symbol_count": ingest_result["symbol_count"],
        "line_metric_count": ingest_result["line_metric_count"],
        "sample_count": ingest_result["sample_count"],
        "issue_count": ingest_result["issue_count"],
    }


def _run_command(
    runner: CommandRunner,
    command: list[str],
    **kwargs: Any,
) -> subprocess.CompletedProcess[str]:
    try:
        return runner(command, **kwargs)
    except OSError as exc:
        return subprocess.CompletedProcess(args=command, returncode=127, stdout="", stderr=str(exc))


def _resolve_cwd(*, project_root: Path, cwd: Path | None) -> Path:
    resolved = cwd or project_root
    resolved = resolved.expanduser()
    if not resolved.is_absolute():
        resolved = (project_root / resolved).resolve()
    return resolved


def _artifact_entry(path: Path, *, kind: str, role: str) -> dict[str, Any]:
    content_type = "text/html" if path.suffix.lower() == ".html" else "application/octet-stream"
    if path.suffix.lower() == ".json":
        content_type = "application/json"
    return {
        "path": str(path),
        "kind": kind,
        "profiler": "memray",
        "role": role,
        "content_type": content_type,
        "size_bytes": path.stat().st_size if path.exists() else None,
    }


def _append_tools_used(store: RunStore, run_id: str, tool_name: str) -> None:
    meta = store.read_json(run_id, "meta.json")
    if not isinstance(meta, dict):
        meta = {}
    tools_used = list(meta.get("tools_used") or [])
    if tool_name not in tools_used:
        tools_used.append(tool_name)
    meta["tools_used"] = tools_used
    store.write_json(run_id, "meta.json", meta)


def _set_run_status(store: RunStore, run_id: str, run_status: str) -> None:
    meta = store.read_json(run_id, "meta.json")
    if not isinstance(meta, dict):
        meta = {}
    meta["run_status"] = run_status
    store.write_json(run_id, "meta.json", meta)


def _raise_for_returncode(label: str, result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode == 0:
        return
    detail = (result.stderr or result.stdout or f"{label} exited with {result.returncode}").strip()
    raise RuntimeError(f"{label} failed ({result.returncode}): {detail[-4000:]}")


def _command_failure(label: str, result: subprocess.CompletedProcess[str]) -> str | None:
    if result.returncode == 0:
        return None
    detail = (result.stderr or result.stdout or f"{label} exited with {result.returncode}").strip()
    return f"{label} failed ({result.returncode}): {detail[-4000:]}"


def _merge_error_text(stderr: str, failure_error: str) -> str:
    if not stderr:
        return failure_error
    if failure_error in stderr:
        return stderr
    return f"{stderr.rstrip()}\n{failure_error}"


def _write_failed_memray_run(
    store: RunStore,
    *,
    run_id: str,
    label: str | None,
    scenario: str | None,
    target: str | None,
    command: str,
    command_args: list[str],
    project_root: Path,
    cwd: Path,
    capture_path: Path,
    stats_path: Path,
    flamegraph_path: Path | None,
    run_command: list[str],
    stats_command: list[str],
    flamegraph_command: list[str] | None,
    completed: subprocess.CompletedProcess[str],
    stats_completed: subprocess.CompletedProcess[str] | None,
    flamegraph_completed: subprocess.CompletedProcess[str] | None,
    failure_stage: str,
    failure_error: str,
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": label or run_id,
            "created_at": created_at,
            "scenario": scenario or "memray_run",
            "target": target,
            "git_sha": None,
            "baseline_of": None,
            "tools_used": ["memray", "memray_profile_runner"],
            "run_status": "failed",
        },
        summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 0.0, "p95_ms": 0.0, "total_issues": 0},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=[],
        profile_samples=[],
        issues=[],
    )

    artifact_entries: list[dict[str, Any]] = []
    if stats_path.exists():
        artifact_entries.append(_artifact_entry(stats_path, kind="raw", role="stats_export"))
    if capture_path.exists():
        artifact_entries.append(_artifact_entry(capture_path, kind="raw", role="capture"))
    if flamegraph_path is not None and flamegraph_path.exists():
        artifact_entries.append(_artifact_entry(flamegraph_path, kind="derived", role="flamegraph"))

    raw_artifact_path = stats_path if stats_path.exists() else capture_path if capture_path.exists() else None
    manifest_path = store.write_artifact_manifest(
        run_id,
        {
            "manifest_version": 1,
            "profiler": "memray",
            "raw_artifact_path": str(raw_artifact_path) if raw_artifact_path is not None else None,
            "source_artifact_path": str(raw_artifact_path) if raw_artifact_path is not None else None,
            "raw_metadata": _memray_raw_metadata(
                command=command,
                command_args=command_args,
                project_root=project_root,
                cwd=cwd,
                capture_path=capture_path,
                stats_path=stats_path,
                flamegraph_path=flamegraph_path,
                run_command=run_command,
                stats_command=stats_command,
                flamegraph_command=flamegraph_command,
                command_returncode=completed.returncode,
                stats_returncode=stats_completed.returncode if stats_completed is not None else None,
                flamegraph_returncode=flamegraph_completed.returncode if flamegraph_completed is not None else None,
                failure_stage=failure_stage,
                failure_error=failure_error,
            ),
            "artifacts": artifact_entries,
            "generated_at": created_at,
            "normalized_files": store.list_existing_normalized_files(run_id),
        },
    )

    return {
        "run_id": run_id,
        "status": "failed",
        "profiler": "memray",
        "artifact_path": str(raw_artifact_path or stats_path),
        "capture_path": str(capture_path),
        "stats_path": str(stats_path) if stats_path.exists() else None,
        "flamegraph_path": str(flamegraph_path) if flamegraph_path is not None and flamegraph_path.exists() else None,
        "manifest_path": str(manifest_path),
        "command": run_command,
        "stats_command": stats_command,
        "flamegraph_command": flamegraph_command,
        "returncode": _failed_workflow_returncode(
            completed.returncode,
            stats_completed.returncode if stats_completed is not None else None,
            flamegraph_completed.returncode if flamegraph_completed is not None else None,
        ),
        "stats_returncode": stats_completed.returncode if stats_completed is not None else -1,
        "flamegraph_returncode": flamegraph_completed.returncode if flamegraph_completed is not None else None,
        "stdout": completed.stdout,
        "stderr": _merge_error_text(completed.stderr, failure_error),
        "symbol_count": 0,
        "line_metric_count": 0,
        "sample_count": 0,
        "issue_count": 0,
    }


def _patch_memray_manifest(
    store: RunStore,
    run_id: str,
    *,
    command: str,
    command_args: list[str],
    project_root: Path,
    cwd: Path,
    capture_path: Path,
    stats_path: Path,
    flamegraph_path: Path | None,
    run_command: list[str],
    stats_command: list[str],
    flamegraph_command: list[str] | None,
    command_returncode: int,
    stats_returncode: int,
    flamegraph_returncode: int | None,
    failure_stage: str | None,
    failure_error: str | None,
) -> None:
    manifest = store.read_artifact_manifest(run_id)
    raw_metadata = dict(manifest.get("raw_metadata") or {})
    raw_metadata.update(
        _memray_raw_metadata(
            command=command,
            command_args=command_args,
            project_root=project_root,
            cwd=cwd,
            capture_path=capture_path,
            stats_path=stats_path,
            flamegraph_path=flamegraph_path,
            run_command=run_command,
            stats_command=stats_command,
            flamegraph_command=flamegraph_command,
            command_returncode=command_returncode,
            stats_returncode=stats_returncode,
            flamegraph_returncode=flamegraph_returncode,
            failure_stage=failure_stage,
            failure_error=failure_error,
        )
    )
    manifest["raw_metadata"] = raw_metadata
    store.write_artifact_manifest(run_id, manifest)


def _memray_raw_metadata(
    *,
    command: str,
    command_args: list[str],
    project_root: Path,
    cwd: Path,
    capture_path: Path,
    stats_path: Path,
    flamegraph_path: Path | None,
    run_command: list[str],
    stats_command: list[str],
    flamegraph_command: list[str] | None,
    command_returncode: int,
    stats_returncode: int | None,
    flamegraph_returncode: int | None,
    failure_stage: str | None,
    failure_error: str | None,
) -> dict[str, Any]:
    metadata = {
        "runner": "memray_profile_runner",
        "command": command,
        "command_args": command_args,
        "project_root": str(project_root),
        "cwd": str(cwd),
        "capture_path": str(capture_path),
        "stats_path": str(stats_path),
        "flamegraph_path": str(flamegraph_path) if flamegraph_path is not None else None,
        "capture_command": run_command,
        "stats_command": stats_command,
        "flamegraph_command": flamegraph_command,
        "command_returncode": command_returncode,
        "stats_returncode": stats_returncode,
        "flamegraph_returncode": flamegraph_returncode,
    }
    if failure_stage is not None:
        metadata["failure_stage"] = failure_stage
    if failure_error is not None:
        metadata["failure_error"] = failure_error
    return metadata


def _workflow_returncode(
    command_returncode: int,
    stats_returncode: int,
    flamegraph_returncode: int | None,
) -> int:
    for value in (command_returncode, stats_returncode, flamegraph_returncode):
        if value not in (None, 0):
            return int(value)
    return 0


def _failed_workflow_returncode(
    command_returncode: int,
    stats_returncode: int | None,
    flamegraph_returncode: int | None,
) -> int:
    returncode = _workflow_returncode(command_returncode, stats_returncode or 0, flamegraph_returncode)
    return returncode if returncode != 0 else 1
