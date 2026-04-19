from __future__ import annotations

import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable

from backend.app.adapters.base import AdapterPlan
from backend.app.adapters.pyinstrument_adapter import PyInstrumentAdapter
from backend.app.adapters.scalene_adapter import ScaleneAdapter
from backend.app.adapters.viztracer_adapter import VizTracerAdapter
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.storage.run_store import RunStore


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def build_pytest_profile_plan(
    *,
    profiler_name: str,
    output_format: str,
    output_dir: Path,
    command: str,
) -> AdapterPlan:
    normalized = profiler_name.strip().lower().replace("_", "-")
    command_args = shlex.split(command)

    if normalized in {"py-spy", "pyspy"}:
        if output_format != "speedscope":
            raise ValueError("pytest_profile with py-spy currently supports only output_format=speedscope")
        output = output_dir / "artifacts" / "pyspy" / "profile.speedscope.json"
        return AdapterPlan(
            name="py-spy",
            command=["py-spy", "record", "--format", output_format, "-o", str(output), "--", *command_args],
            output_path=output,
            notes="pytest_profile execution wrapped with py-spy record.",
        )

    if normalized == "pyinstrument":
        return PyInstrumentAdapter().build_plan(output_dir=output_dir, target=command_args)

    if normalized == "viztracer":
        return VizTracerAdapter().build_plan(output_dir=output_dir, target=command_args)

    if normalized == "scalene":
        return ScaleneAdapter().build_plan(output_dir=output_dir, target=command_args)

    raise ValueError(
        "pytest_profile currently supports py-spy, pyinstrument, viztracer, and scalene in this MVP"
    )


def run_pytest_profile_once(
    *,
    store: RunStore,
    run_id: str,
    profiler_name: str,
    output_format: str,
    command: str,
    project_root: Path,
    cwd: Path,
    env: dict[str, str],
    scenario: str,
    target: str,
    label: str,
    output_dir: Path | None = None,
    ingest: bool = True,
    ingest_service: ProfileIngestService | None = None,
    command_runner: CommandRunner | None = None,
) -> dict[str, Any]:
    artifact_root = output_dir or store.run_dir(run_id)
    plan = build_pytest_profile_plan(
        profiler_name=profiler_name,
        output_format=output_format,
        output_dir=artifact_root,
        command=command,
    )
    plan.output_path.parent.mkdir(parents=True, exist_ok=True)

    resolved_cwd = cwd.expanduser()
    if not resolved_cwd.is_absolute():
        resolved_cwd = (project_root / resolved_cwd).resolve()

    runner = command_runner or subprocess.run
    completed = runner(
        plan.command,
        cwd=str(resolved_cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    if not plan.output_path.exists():
        raise RuntimeError(
            "pytest_profile command completed but the profiler artifact was not created: "
            f"{plan.output_path}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )

    if ingest:
        ingester = ingest_service or ProfileIngestService(store=store)
        ingester.ingest(
            profiler=plan.name,
            artifact_path=plan.output_path,
            run_id=run_id,
            label=label,
            scenario=scenario,
            target=target,
        )

    return {
        "run_id": run_id,
        "status": "created" if completed.returncode == 0 else "failed",
        "profiler": plan.name,
        "artifact_path": str(plan.output_path),
        "command": plan.command,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
