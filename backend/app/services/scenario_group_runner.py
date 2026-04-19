from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any, Callable, Iterator

from backend.app.schemas import (
    BaselineSelection,
    ScenarioGroupRunRequest,
    ScenarioGroupRunResponse,
    ScenarioRequestStep,
    ScenarioRunRequest,
)
from backend.app.services.issue_annotations import issue_key_from_fields
from backend.app.services.profile_group_aggregation import (
    aggregate_symbol_metrics,
    build_profile_regression_issues,
    compute_stability_from_scores,
    run_score_from_symbol_metrics,
    select_outliers_from_scores,
    select_representative_run_from_symbols,
)
from backend.app.services.memray_profile_runner import run_memray_once
from backend.app.services.pytest_profile_runner import run_pytest_profile_once
from backend.app.services.route_metrics import summarize_route_metrics
from backend.app.services.scenario_runner import _build_regression_issues, execute_http_request, run_scenario
from backend.app.services.scenario_specs import ScenarioSpec, validate_scenario_spec_path
from backend.app.storage.run_store import RunStore


RequestExecutor = Callable[[str, ScenarioRequestStep, int], dict[str, Any]]


def run_scenario_group(
    store: RunStore,
    req: ScenarioGroupRunRequest,
    *,
    request_executor: RequestExecutor | None = None,
) -> ScenarioGroupRunResponse:
    resolved_path, spec = validate_scenario_spec_path(req.scenario_path)
    if spec.type not in {"http_replay", "pytest_profile"}:
        raise ValueError("scenario-groups/run currently supports http_replay and pytest_profile scenario specs")
    if spec.type == "http_replay" and spec.http is None:
        raise ValueError("http section is required for http_replay")
    if spec.type == "pytest_profile" and (spec.command is None or not spec.command.run.strip()):
        raise ValueError("command.run is required for pytest_profile")

    executor = request_executor or execute_http_request
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    group_stamp, group_suffix = _group_timestamp_and_suffix()
    scenario_key = _safe_run_key(spec.id)
    group_id = f"{scenario_key}_{group_stamp}_{group_suffix}"
    aggregate_run_id = f"{scenario_key}_aggregate_{group_stamp}_{group_suffix}"
    project_root = Path(spec.project.root).expanduser().resolve()
    target = _scenario_target(spec, project_root)

    baseline_run_id, baseline_selection = _resolve_group_baseline(
        store,
        spec=spec,
        aggregate_run_id=aggregate_run_id,
        target=target,
        explicit_base_run_id=req.base_run_id,
        created_at=created_at,
    )

    env = _build_env(spec.setup.env, project_root)
    _run_setup_commands(spec, project_root=project_root, env=env, before_group=True)
    child_run_ids: list[str] = []
    child_summaries: list[dict[str, Any]] = []
    child_route_metrics: list[list[dict[str, Any]]] = []
    child_symbol_metrics: list[list[dict[str, Any]]] = []
    child_profile_samples: list[dict[str, Any]] = []
    child_profile_sample_groups: list[list[dict[str, Any]]] = []
    child_issues: list[dict[str, Any]] = []
    child_run_statuses: list[str] = []

    if spec.type == "http_replay":
        with _managed_server(spec, project_root=project_root, env=env, executor=executor):
            for warmup_index in range(spec.run.warmup):
                _run_setup_commands(spec, project_root=project_root, env=env, before_group=False)
                _run_warmup_once(spec, executor=executor)

            for child_index in range(spec.run.repeats):
                _run_setup_commands(spec, project_root=project_root, env=env, before_group=False)
                child_run_id = f"{group_id}_{child_index + 1:03d}"
                child_req = ScenarioRunRequest(
                    base_url=spec.http.base_url,
                    requests=[
                        ScenarioRequestStep.model_validate(step.model_dump(by_alias=True, exclude_none=True))
                        for step in spec.requests
                    ],
                    repeat=1,
                    timeout_seconds=spec.run.timeout_seconds,
                    run_id=child_run_id,
                    label=f"{spec.id} run {child_index + 1}",
                    scenario=spec.id,
                    target=target,
                )
                run_scenario(store, child_req, request_executor=executor)
                _rewrite_child_meta(
                    store,
                    child_run_id,
                    spec=spec,
                    group_id=group_id,
                    target=target,
                    scenario_path=str(resolved_path),
                    run_status="success",
                    extra_tools_used=["scenario_group_runner"],
                )

                child_run_ids.append(child_run_id)
                child_run_statuses.append("success")
                child_summaries.append(_read_summary(store, child_run_id))
                child_route_metrics.append(_read_route_metrics(store, child_run_id))
                profile_samples = _read_profile_samples(store, child_run_id)
                child_profile_sample_groups.append(profile_samples)
                child_profile_samples.extend(profile_samples)
                child_issues.extend(_read_issues(store, child_run_id, run_id_override=aggregate_run_id))
    else:
        profiler_name = spec.profiler.name if spec.profiler is not None else "py-spy"
        profiler_format = spec.profiler.output_format if spec.profiler is not None else "speedscope"
        profiler_key = _resolved_profiler_name(profiler_name)
        command_cwd = Path(spec.command.cwd or project_root) if spec.command is not None else project_root
        memray_enabled = profiler_key == "memray"

        for warmup_index in range(spec.run.warmup):
            _run_setup_commands(spec, project_root=project_root, env=env, before_group=False)
            if memray_enabled:
                with tempfile.TemporaryDirectory(prefix="profboard-memray-profile-") as temp_dir:
                    temp_store = RunStore(runs_dir=Path(temp_dir) / "runs")
                    try:
                        run_memray_once(
                            store=temp_store,
                            run_id=f"{group_id}_warmup_{warmup_index + 1:03d}",
                            command=spec.command.run,
                            project_root=project_root,
                            cwd=command_cwd,
                            env=env,
                            label=f"{spec.id} warmup {warmup_index + 1}",
                            scenario=spec.id,
                            target=target,
                            generate_flamegraph=False,
                        )
                    except Exception:
                        pass
            else:
                with tempfile.TemporaryDirectory(prefix="profboard-pytest-profile-") as temp_dir:
                    run_pytest_profile_once(
                        store=store,
                        run_id=f"{group_id}_warmup_{warmup_index + 1:03d}",
                        profiler_name=profiler_name,
                        output_format=profiler_format,
                        command=spec.command.run,
                        project_root=project_root,
                        cwd=command_cwd,
                        env=env,
                        scenario=spec.id,
                        target=target,
                        label=f"{spec.id} warmup {warmup_index + 1}",
                        output_dir=Path(temp_dir),
                        ingest=False,
                    )

        for child_index in range(spec.run.repeats):
            _run_setup_commands(spec, project_root=project_root, env=env, before_group=False)
            child_run_id = f"{group_id}_{child_index + 1:03d}"
            if memray_enabled:
                try:
                    result = run_memray_once(
                        store=store,
                        run_id=child_run_id,
                        command=spec.command.run,
                        project_root=project_root,
                        cwd=command_cwd,
                        env=env,
                        scenario=spec.id,
                        target=target,
                        label=f"{spec.id} run {child_index + 1}",
                    )
                except Exception as exc:
                    result = _write_failed_memray_child_run(
                        store,
                        run_id=child_run_id,
                        label=f"{spec.id} run {child_index + 1}",
                        scenario=spec.id,
                        target=target,
                        scenario_path=str(resolved_path),
                        project_root=project_root,
                        cwd=command_cwd,
                        command=spec.command.run,
                        error=exc,
                    )
            else:
                result = run_pytest_profile_once(
                    store=store,
                    run_id=child_run_id,
                    profiler_name=profiler_name,
                    output_format=profiler_format,
                    command=spec.command.run,
                    project_root=project_root,
                    cwd=command_cwd,
                    env=env,
                    scenario=spec.id,
                    target=target,
                    label=f"{spec.id} run {child_index + 1}",
                )
            child_run_status = "success" if result.get("status") == "created" else "failed"
            _rewrite_child_meta(
                store,
                child_run_id,
                spec=spec,
                group_id=group_id,
                target=target,
                scenario_path=str(resolved_path),
                run_status=child_run_status,
                extra_tools_used=[
                    "memray_profile_runner" if memray_enabled else "pytest_profile_runner",
                ],
            )

            child_run_ids.append(child_run_id)
            child_run_statuses.append(child_run_status)
            child_summaries.append(_read_summary(store, child_run_id))
            child_route_metrics.append(_read_route_metrics(store, child_run_id))
            child_symbol_metrics.append(_read_symbol_metrics(store, child_run_id))
            profile_samples = _read_profile_samples(store, child_run_id)
            child_profile_sample_groups.append(profile_samples)
            child_profile_samples.extend(profile_samples)
            child_issues.extend(_read_issues(store, child_run_id, run_id_override=aggregate_run_id))

    aggregate_route_metrics: list[dict[str, Any]] = []
    aggregate_symbol_metrics_list: list[dict[str, Any]] = []
    aggregate_issues = _dedupe_issues(child_issues)
    aggregate_run_status = "success"

    if spec.type == "http_replay":
        aggregate_route_metrics = _aggregate_route_metrics(
            child_route_metrics,
            scenario=spec.id,
            strategy=spec.aggregate.strategy,
        )
        if baseline_run_id is not None:
            baseline_route_metrics = store.read_json_optional(baseline_run_id, "normalized/route_metrics.json", [])
            aggregate_issues.extend(
                _merge_issues(
                    _build_regression_issues(
                        run_id=aggregate_run_id,
                        route_metrics=aggregate_route_metrics,
                        base_route_metrics=baseline_route_metrics,
                    ),
                    run_id=aggregate_run_id,
                    source_run_id=aggregate_run_id,
                )
            )
        aggregate_issues = _dedupe_issues(aggregate_issues)
        representative_run_id = _select_representative_run(child_run_ids, child_route_metrics, aggregate_route_metrics)
        outlier_run_ids = _select_outliers(
            child_run_ids,
            child_route_metrics,
            drop_highest=spec.aggregate.drop_highest,
            drop_lowest=spec.aggregate.drop_lowest,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        stability = _compute_stability(child_route_metrics, threshold_cv=spec.aggregate.noisy_threshold_cv)
        summary = {
            "cpu_total_pct": _aggregate_float_values(
                [float(summary.get("cpu_total_pct", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "peak_alloc_mb": _aggregate_float_values(
                [float(summary.get("peak_alloc_mb", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "p95_ms": summarize_route_metrics(aggregate_route_metrics).get("route_p95_ms", 0.0),
            "total_issues": len(aggregate_issues),
        }
    else:
        successful_child_indexes = [index for index, status in enumerate(child_run_statuses) if status == "success"]
        successful_child_run_ids = [child_run_ids[index] for index in successful_child_indexes]
        successful_child_summaries = [child_summaries[index] for index in successful_child_indexes]
        successful_child_symbol_metrics = [child_symbol_metrics[index] for index in successful_child_indexes]
        successful_child_profile_samples = [
            sample
            for index in successful_child_indexes
            for sample in child_profile_sample_groups[index]
        ]
        aggregate_symbol_metrics_list = aggregate_symbol_metrics(
            successful_child_symbol_metrics,
            strategy=spec.aggregate.strategy,
        )
        target_summary = {
            "cpu_total_pct": _aggregate_float_values(
                [float(summary.get("cpu_total_pct", 0.0)) for summary in successful_child_summaries],
                spec.aggregate.strategy,
            ),
            "peak_alloc_mb": _aggregate_float_values(
                [float(summary.get("peak_alloc_mb", 0.0)) for summary in successful_child_summaries],
                spec.aggregate.strategy,
            ),
            "p95_ms": _aggregate_float_values(
                [float(summary.get("p95_ms", 0.0)) for summary in successful_child_summaries],
                spec.aggregate.strategy,
            ),
        }
        if baseline_run_id is not None:
            baseline_summary = store.read_json_optional(baseline_run_id, "normalized/summary.json", {})
            aggregate_issues.extend(
                _merge_issues(
                    build_profile_regression_issues(
                        run_id=aggregate_run_id,
                        target_summary=target_summary,
                        base_summary=baseline_summary if isinstance(baseline_summary, dict) else {},
                        target_ref=spec.id,
                        stability=None,
                    ),
                    run_id=aggregate_run_id,
                    source_run_id=aggregate_run_id,
                )
            )
        aggregate_issues = _dedupe_issues(aggregate_issues)
        representative_run_id = select_representative_run_from_symbols(
            successful_child_run_ids,
            successful_child_symbol_metrics,
            aggregate_symbol_metrics_list,
        )
        child_scores = [run_score_from_symbol_metrics(metrics) for metrics in successful_child_symbol_metrics]
        outlier_run_ids = select_outliers_from_scores(
            successful_child_run_ids,
            child_scores,
            drop_highest=spec.aggregate.drop_highest,
            drop_lowest=spec.aggregate.drop_lowest,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        stability = compute_stability_from_scores(
            child_scores,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        if any(status != "success" for status in child_run_statuses):
            stability = "failed"
            aggregate_run_status = "failed"
        child_profile_samples = successful_child_profile_samples
        summary = {
            "cpu_total_pct": target_summary["cpu_total_pct"],
            "peak_alloc_mb": target_summary["peak_alloc_mb"],
            "p95_ms": target_summary["p95_ms"],
            "total_issues": len(aggregate_issues),
        }
    meta = {
        "run_id": aggregate_run_id,
        "label": f"{spec.id} aggregate",
        "created_at": created_at,
        "scenario": spec.id,
        "scenario_id": spec.id,
        "scenario_type": spec.type,
        "scenario_path": str(resolved_path),
        "target": target,
        "git_sha": None,
        "baseline_of": baseline_run_id,
        "repo_root": str(project_root),
        "tools_used": ["scenario_group_runner"],
        "group_id": group_id,
        "run_role": "aggregate",
        "run_status": aggregate_run_status,
        "aggregate_of": child_run_ids,
        "representative_run_id": representative_run_id,
        "outlier_run_ids": outlier_run_ids,
        "stability": stability,
    }

    store.write_run(
        aggregate_run_id,
        meta=meta,
        summary=summary,
        symbols=[],
        edges=[],
        symbol_metrics=aggregate_symbol_metrics_list,
        line_metrics=[],
        route_metrics=aggregate_route_metrics,
        profile_samples=child_profile_samples,
        issues=aggregate_issues,
    )

    group_artifact = {
        "group_id": group_id,
        "aggregate_run_id": aggregate_run_id,
        "scenario_id": spec.id,
        "scenario_type": spec.type,
        "scenario_path": str(resolved_path),
        "target": target,
        "created_at": created_at,
        "child_run_count": len(child_run_ids),
        "repeat_count": spec.run.repeats,
        "warmup_count": spec.run.warmup,
        "aggregate_strategy": spec.aggregate.strategy,
        "baseline_run_id": baseline_run_id,
        "baseline_selection": baseline_selection.model_dump() if baseline_selection is not None else None,
        "child_run_ids": child_run_ids,
        "child_run_statuses": child_run_statuses,
        "representative_run_id": representative_run_id,
        "outlier_run_ids": outlier_run_ids,
        "stability": stability,
        "child_summaries": child_summaries,
        "aggregate_summary": summary,
        "aggregate_route_metrics": aggregate_route_metrics,
        "aggregate_symbol_metrics": aggregate_symbol_metrics_list,
    }
    artifacts_dir = store.run_dir(aggregate_run_id) / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    group_artifact_path = store.write_json(aggregate_run_id, "artifacts/scenario_group.json", group_artifact)

    normalized_files = store.list_existing_normalized_files(aggregate_run_id)
    manifest_path = store.write_artifact_manifest(
        aggregate_run_id,
        {
            "manifest_version": 1,
            "profiler": "scenario_group_runner",
            "raw_artifact_path": str(group_artifact_path),
            "source_artifact_path": str(resolved_path),
            "raw_metadata": {
                "group_id": group_id,
                "scenario_id": spec.id,
                "scenario_type": spec.type,
                "scenario_path": str(resolved_path),
                "repeat_count": spec.run.repeats,
                "warmup_count": spec.run.warmup,
                "aggregate_strategy": spec.aggregate.strategy,
                "outlier_run_ids": outlier_run_ids,
                "child_run_ids": child_run_ids,
                "child_run_statuses": child_run_statuses,
                "child_run_count": len(child_run_ids),
                "baseline_run_id": baseline_run_id,
                "baseline_selection": baseline_selection.model_dump() if baseline_selection is not None else None,
                "representative_run_id": representative_run_id,
                "stability": stability,
                "server_mode": spec.server.mode if spec.server else None,
                "server_command": spec.server.command if spec.server else None,
                "http_base_url": spec.http.base_url if spec.http is not None else None,
                "command_run": spec.command.run if spec.command is not None else None,
                "command_cwd": spec.command.cwd if spec.command is not None else None,
                "profiler_name": spec.profiler.name if spec.profiler is not None else None,
                "profiler_output_format": spec.profiler.output_format if spec.profiler is not None else None,
                "setup_before_group": spec.setup.before_group,
                "setup_before_each": spec.setup.before_each,
            },
            "artifacts": [
                {
                    "path": str(group_artifact_path),
                    "kind": "raw",
                    "profiler": "scenario_group_runner",
                    "role": "scenario_group",
                    "content_type": "application/json",
                    "size_bytes": group_artifact_path.stat().st_size,
                },
                *[
                    {
                        "path": path,
                        "kind": "normalized",
                        "profiler": "scenario_group_runner",
                        "role": Path(path).stem,
                        "content_type": "application/json",
                        "size_bytes": None,
                    }
                    for path in normalized_files
                ],
            ],
            "generated_at": created_at,
            "normalized_files": normalized_files,
        },
    )

    regression_kinds = {
        "request_regression",
        "profile_cpu_regression",
        "profile_memory_regression",
        "profile_latency_regression",
    }
    regression_count = len([issue for issue in aggregate_issues if issue.get("issue_kind") in regression_kinds])
    return ScenarioGroupRunResponse(
        status="created",
        group_id=group_id,
        scenario_id=spec.id,
        scenario_type=spec.type,
        aggregate_run_id=aggregate_run_id,
        child_run_ids=child_run_ids,
        child_run_count=len(child_run_ids),
        representative_run_id=representative_run_id,
        outlier_run_ids=outlier_run_ids,
        baseline_run_id=baseline_run_id,
        baseline_selection=baseline_selection,
        stability=stability,
        regression_count=regression_count,
        artifact_paths=[str(group_artifact_path), str(manifest_path)],
    )


def get_scenario_group(store: RunStore, group_id: str) -> dict[str, Any]:
    for meta in store.list_runs():
        if meta.get("group_id") != group_id or meta.get("run_role") != "aggregate":
            continue
        run_id = meta.get("run_id")
        if not isinstance(run_id, str):
            continue
        group_path = store.run_dir(run_id) / "artifacts" / "scenario_group.json"
        if not group_path.exists():
            continue
        return json.loads(group_path.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"scenario group not found: {group_id}")


def _rewrite_child_meta(
    store: RunStore,
    child_run_id: str,
    *,
    spec: ScenarioSpec,
    group_id: str,
    target: str,
    scenario_path: str,
    run_status: str = "success",
    extra_tools_used: list[str] | None = None,
) -> None:
    meta = store.read_json(child_run_id, "meta.json")
    if not isinstance(meta, dict):
        meta = {}
    meta.update(
        {
            "scenario": spec.id,
            "scenario_id": spec.id,
            "scenario_type": spec.type,
            "scenario_path": scenario_path,
            "target": target,
            "repo_root": str(Path(spec.project.root).expanduser().resolve()),
            "group_id": group_id,
            "run_role": "child",
            "run_status": run_status,
            "aggregate_of": [],
            "representative_run_id": None,
            "stability": None,
        }
    )
    tools_used = list(meta.get("tools_used") or [])
    for tool in ["scenario_group_runner", *(extra_tools_used or [])]:
        if tool not in tools_used:
            tools_used.append(tool)
    meta["tools_used"] = tools_used
    store.write_json(child_run_id, "meta.json", meta)


def _write_failed_memray_child_run(
    store: RunStore,
    *,
    run_id: str,
    label: str,
    scenario: str,
    target: str,
    scenario_path: str,
    project_root: Path,
    cwd: Path,
    command: str,
    error: Exception,
) -> dict[str, Any]:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    resolved_cwd = cwd.expanduser()
    if not resolved_cwd.is_absolute():
        resolved_cwd = (project_root / resolved_cwd).resolve()
    command_args = shlex.split(command)
    memray_dir = store.run_dir(run_id) / "artifacts" / "memray"
    capture_path = memray_dir / "memray.bin"
    stats_path = memray_dir / "memray.stats.json"
    flamegraph_path = memray_dir / "flamegraph.html"
    run_command = ["memray", "run", "-o", str(capture_path), *command_args]
    stats_command = ["memray", "stats", "--json", "-f", "-o", str(stats_path), str(capture_path)]
    flamegraph_command = ["memray", "flamegraph", "-f", "-o", str(flamegraph_path), str(capture_path)]

    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": label,
            "created_at": created_at,
            "scenario": scenario,
            "scenario_id": scenario,
            "scenario_type": "pytest_profile",
            "scenario_path": scenario_path,
            "target": target,
            "git_sha": None,
            "baseline_of": None,
            "repo_root": str(project_root),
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

    artifacts = []
    if stats_path.exists():
        artifacts.append(_artifact_entry(stats_path, kind="raw", profiler="memray", role="stats_export"))
    if capture_path.exists():
        artifacts.append(_artifact_entry(capture_path, kind="raw", profiler="memray", role="capture"))
    if flamegraph_path.exists():
        artifacts.append(_artifact_entry(flamegraph_path, kind="derived", profiler="memray", role="flamegraph"))
    raw_artifact_path = stats_path if stats_path.exists() else capture_path if capture_path.exists() else None
    manifest_path = store.write_artifact_manifest(
        run_id,
        {
            "manifest_version": 1,
            "profiler": "memray",
            "raw_artifact_path": str(raw_artifact_path) if raw_artifact_path is not None else None,
            "source_artifact_path": str(raw_artifact_path) if raw_artifact_path is not None else None,
            "raw_metadata": {
                "runner": "memray_profile_runner",
                "command": command,
                "command_args": command_args,
                "project_root": str(project_root),
                "cwd": str(resolved_cwd),
                "capture_path": str(capture_path),
                "stats_path": str(stats_path),
                "flamegraph_path": str(flamegraph_path),
                "capture_command": run_command,
                "stats_command": stats_command,
                "flamegraph_command": flamegraph_command,
                "failure_stage": "scenario_group_memray_child",
                "failure_error": str(error),
            },
            "artifacts": artifacts,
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
        "flamegraph_path": str(flamegraph_path) if flamegraph_path.exists() else None,
        "manifest_path": str(manifest_path),
        "command": run_command,
        "stats_command": stats_command,
        "flamegraph_command": flamegraph_command,
        "returncode": 1,
        "stats_returncode": -1,
        "flamegraph_returncode": None,
        "stdout": "",
        "stderr": str(error),
        "symbol_count": 0,
        "line_metric_count": 0,
        "sample_count": 0,
        "issue_count": 0,
    }


def _artifact_entry(path: Path, *, kind: str, profiler: str, role: str) -> dict[str, Any]:
    content_type = "text/html" if path.suffix.lower() == ".html" else "application/octet-stream"
    if path.suffix.lower() == ".json":
        content_type = "application/json"
    return {
        "path": str(path),
        "kind": kind,
        "profiler": profiler,
        "role": role,
        "content_type": content_type,
        "size_bytes": path.stat().st_size if path.exists() else None,
    }


def _read_summary(store: RunStore, run_id: str) -> dict[str, Any]:
    summary = store.read_normalized_dict(run_id, "summary.json")
    return summary if isinstance(summary, dict) else {}


def _read_route_metrics(store: RunStore, run_id: str) -> list[dict[str, Any]]:
    route_metrics = store.read_json(run_id, "normalized/route_metrics.json")
    return route_metrics if isinstance(route_metrics, list) else []


def _read_symbol_metrics(store: RunStore, run_id: str) -> list[dict[str, Any]]:
    symbol_metrics = store.read_json(run_id, "normalized/symbol_metrics.json")
    return symbol_metrics if isinstance(symbol_metrics, list) else []


def _read_profile_samples(store: RunStore, run_id: str) -> list[dict[str, Any]]:
    samples = store.read_json(run_id, "normalized/profile_samples.json")
    return samples if isinstance(samples, list) else []


def _read_issues(store: RunStore, run_id: str, *, run_id_override: str | None = None) -> list[dict[str, Any]]:
    issues = store.read_json(run_id, "normalized/issues.json")
    if not isinstance(issues, list):
        return []
    merged: list[dict[str, Any]] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        source_run_id = str(issue.get("run_id") or run_id)
        merged.append(_merge_issue(issue, run_id=run_id_override or run_id, source_run_id=source_run_id))
    return merged


def _merge_issue(issue: dict[str, Any], *, run_id: str, source_run_id: str | None = None) -> dict[str, Any]:
    merged = dict(issue)
    merged["run_id"] = run_id
    evidence = merged.get("evidence") if isinstance(merged.get("evidence"), dict) else {}
    evidence = dict(evidence)
    if source_run_id:
        evidence.setdefault("source_run_id", source_run_id)
    merged["evidence"] = evidence
    return merged


def _merge_issues(
    issues: list[dict[str, Any]],
    *,
    run_id: str,
    source_run_id: str | None = None,
) -> list[dict[str, Any]]:
    return [_merge_issue(issue, run_id=run_id, source_run_id=source_run_id) for issue in issues if isinstance(issue, dict)]


def _dedupe_issues(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        key = _issue_identity(issue)
        deduped[key] = issue
    return sorted(deduped.values(), key=lambda item: (float(item.get("score", 0.0)), str(item.get("target_ref") or "")), reverse=True)


def _issue_identity(issue: dict[str, Any]) -> str:
    issue_key = issue.get("issue_key")
    if isinstance(issue_key, str) and issue_key.strip():
        return issue_key.strip()
    return issue_key_from_fields(
        issue_kind=str(issue.get("issue_kind") or ""),
        target_type=str(issue.get("target_type") or ""),
        target_ref=str(issue.get("target_ref") or ""),
    )


def _aggregate_route_metrics(
    child_route_metrics: list[list[dict[str, Any]]],
    *,
    scenario: str,
    strategy: str,
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
    for route_metrics in child_route_metrics:
        for metric in route_metrics:
            route = str(metric.get("route") or "")
            if not route:
                continue
            method = metric.get("method")
            key = (route, str(method) if method is not None else None)
            entry = grouped.setdefault(
                key,
                {
                    "route": route,
                    "method": method,
                    "request_count_values": [],
                    "p50_values": [],
                    "p95_values": [],
                    "p99_values": [],
                    "max_values": [],
                    "cpu_values": [],
                    "wall_values": [],
                    "alloc_values": [],
                    "sample_count": 0,
                    "error_count": 0,
                    "issue_count": 0,
                    "source_profiler": metric.get("source_profiler"),
                },
            )
            entry["request_count_values"].append(int(metric.get("request_count", 0)))
            entry["p50_values"].append(float(metric.get("p50_ms", 0.0)))
            entry["p95_values"].append(float(metric.get("p95_ms", 0.0)))
            entry["p99_values"].append(float(metric.get("p99_ms", 0.0)))
            entry["max_values"].append(float(metric.get("max_ms", 0.0)))
            entry["cpu_values"].append(float(metric.get("cpu_pct", 0.0)))
            entry["wall_values"].append(float(metric.get("wall_ms", 0.0)))
            entry["alloc_values"].append(float(metric.get("alloc_mb", 0.0)))
            entry["sample_count"] += int(metric.get("sample_count", 0))
            entry["error_count"] += int(metric.get("error_count", 0))
            entry["issue_count"] += int(metric.get("issue_count", 0))
            if entry.get("source_profiler") is None and metric.get("source_profiler") is not None:
                entry["source_profiler"] = metric.get("source_profiler")

    aggregate: list[dict[str, Any]] = []
    for (route, method), entry in grouped.items():
        request_count = sum(entry["request_count_values"])
        p50_ms = _aggregate_float_values(entry["p50_values"], strategy)
        p95_ms = _aggregate_float_values(entry["p95_values"], strategy)
        p99_ms = _aggregate_float_values(entry["p99_values"], strategy)
        max_ms = max(entry["max_values"]) if entry["max_values"] else 0.0
        cpu_pct = _aggregate_float_values(entry["cpu_values"], strategy)
        wall_ms = _aggregate_float_values(entry["wall_values"], strategy)
        alloc_mb = _aggregate_float_values(entry["alloc_values"], strategy)
        aggregate.append(
            {
                "route": route,
                "method": method,
                "request_count": int(request_count),
                "p50_ms": round(p50_ms, 4),
                "p95_ms": round(p95_ms, 4),
                "p99_ms": round(p99_ms, 4),
                "max_ms": round(max_ms, 4),
                "cpu_pct": round(cpu_pct, 4),
                "wall_ms": round(wall_ms, 4),
                "alloc_mb": round(alloc_mb, 4),
                "sample_count": int(entry["sample_count"]),
                "error_count": int(entry["error_count"]),
                "issue_count": int(entry["issue_count"]),
                "hot_score": round(
                    (p95_ms + wall_ms + cpu_pct + alloc_mb) / 4.0,
                    4,
                ),
                "source_profiler": entry.get("source_profiler") or "scenario_group_runner",
                "scenario": scenario,
            }
        )
    aggregate.sort(key=lambda item: (item["p95_ms"], item["request_count"]), reverse=True)
    return aggregate


def _select_representative_run(
    child_run_ids: list[str],
    child_route_metrics: list[list[dict[str, Any]]],
    aggregate_route_metrics: list[dict[str, Any]],
) -> str | None:
    if not child_run_ids:
        return None
    aggregate_by_route = {(m["route"], m.get("method")): m for m in aggregate_route_metrics}
    scores: list[tuple[float, str]] = []
    for run_id, route_metrics in zip(child_run_ids, child_route_metrics):
        score = 0.0
        for metric in route_metrics:
            key = (metric.get("route"), metric.get("method"))
            aggregate_metric = aggregate_by_route.get(key)
            if aggregate_metric is None:
                continue
            score += abs(float(metric.get("p95_ms", 0.0)) - float(aggregate_metric.get("p95_ms", 0.0)))
        scores.append((score, run_id))
    scores.sort(key=lambda item: (item[0], item[1]))
    return scores[0][1]


def _select_outliers(
    child_run_ids: list[str],
    child_route_metrics: list[list[dict[str, Any]]],
    *,
    drop_highest: int,
    drop_lowest: int,
    threshold_cv: float,
) -> list[str]:
    scores = [_child_score(route_metrics) for route_metrics in child_route_metrics]
    paired = list(zip(scores, child_run_ids))
    if not paired:
        return []
    outliers: set[str] = set()
    if drop_highest > 0:
        for _, run_id in sorted(paired, key=lambda item: item[0], reverse=True)[:drop_highest]:
            outliers.add(run_id)
    if drop_lowest > 0:
        for _, run_id in sorted(paired, key=lambda item: item[0])[:drop_lowest]:
            outliers.add(run_id)
    if len(scores) >= 2:
        avg = mean(scores)
        if avg > 0:
            deviation = pstdev(scores) if len(scores) > 1 else 0.0
            if deviation / avg > threshold_cv:
                center = median(scores)
                for score, run_id in paired:
                    if abs(score - center) > deviation:
                        outliers.add(run_id)
    return sorted(outliers)


def _compute_stability(child_route_metrics: list[list[dict[str, Any]]], *, threshold_cv: float) -> str:
    scores = [_child_score(route_metrics) for route_metrics in child_route_metrics]
    if len(scores) < 2:
        return "insufficient_samples"
    avg = mean(scores)
    if avg <= 0:
        return "insufficient_samples"
    deviation = pstdev(scores)
    return "noisy" if deviation / avg > threshold_cv else "stable"


def _child_score(route_metrics: list[dict[str, Any]]) -> float:
    if not route_metrics:
        return 0.0
    return _median([float(metric.get("p95_ms", 0.0)) for metric in route_metrics])


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    return float(median(values))


def _aggregate_float_values(values: list[float], strategy: str) -> float:
    if not values:
        return 0.0
    if strategy == "mean":
        return round(float(mean(values)), 4)
    return round(float(median(values)), 4)


def _resolve_group_baseline(
    store: RunStore,
    *,
    spec: ScenarioSpec,
    aggregate_run_id: str,
    target: str,
    explicit_base_run_id: str | None,
    created_at: str,
) -> tuple[str | None, BaselineSelection]:
    if explicit_base_run_id is not None:
        if not store.exists(explicit_base_run_id):
            raise FileNotFoundError(f"baseline run not found: {explicit_base_run_id}")
        selection = BaselineSelection(
            target_run_id=aggregate_run_id,
            base_run_id=explicit_base_run_id,
            baseline_selection="explicit",
            baseline_reason="explicit base_run_id provided",
            selected=True,
            selected_by="explicit",
            matched_fields=["base_run_id"],
            candidate_run_ids=[explicit_base_run_id],
            candidates=[_candidate_for_run(store, explicit_base_run_id)],
        )
        return explicit_base_run_id, selection

    if spec.baseline.select == "none":
        selection = BaselineSelection(
            target_run_id=aggregate_run_id,
            base_run_id=None,
            baseline_selection="unresolved",
            baseline_reason="baseline selection disabled",
            selected=False,
            selected_by="none",
            reason="baseline selection disabled",
            candidate_run_ids=[],
            candidates=[],
        )
        return None, selection

    candidates = []
    created_dt = _parse_created_at(created_at)
    for meta in store.list_runs():
        run_id = meta.get("run_id")
        if not isinstance(run_id, str) or run_id == aggregate_run_id:
            continue
        if meta.get("run_role") != "aggregate":
            continue
        if meta.get("run_status") not in (None, "success"):
            continue
        scenario_value = meta.get("scenario_id") or meta.get("scenario")
        if scenario_value != spec.id:
            continue
        if meta.get("target") != target:
            continue
        if not _is_older_than(meta.get("created_at"), created_dt):
            continue
        candidates.append(_candidate_for_run(store, run_id))

    candidates.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("run_id") or "")), reverse=True)
    selected = candidates[0] if candidates else None
    if selected is None:
        selection = BaselineSelection(
            target_run_id=aggregate_run_id,
            base_run_id=None,
            baseline_selection="unresolved",
            baseline_reason="no baseline candidates found",
            selected=False,
            selected_by="none",
            reason="no baseline candidates found",
            candidate_run_ids=[],
            candidates=[],
        )
        return None, selection

    selection = BaselineSelection(
        target_run_id=aggregate_run_id,
        base_run_id=str(selected["run_id"]),
        baseline_selection="auto",
        baseline_reason="matched most recent older aggregate run with same scenario and compatible target",
        selected=True,
        selected_by="scenario_target",
        reason="matched most recent older aggregate run with same scenario and compatible target",
        matched_fields=["scenario", "target"],
        candidate_run_ids=[str(candidate["run_id"]) for candidate in candidates],
        candidates=candidates,
    )
    return str(selected["run_id"]), selection


def _candidate_for_run(store: RunStore, run_id: str) -> dict[str, Any]:
    meta = store.read_json(run_id, "meta.json")
    if not isinstance(meta, dict):
        meta = {}
    return {
        "run_id": run_id,
        "created_at": meta.get("created_at"),
        "scenario": meta.get("scenario"),
        "scenario_id": meta.get("scenario_id"),
        "scenario_type": meta.get("scenario_type"),
        "target": meta.get("target"),
        "baseline_of": meta.get("baseline_of"),
        "group_id": meta.get("group_id"),
        "run_role": meta.get("run_role"),
    }


def _parse_created_at(value: str | None) -> datetime:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed
        except ValueError:
            pass
    return datetime.min.replace(tzinfo=timezone.utc)


def _is_older_than(value: Any, target: datetime) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return _parse_created_at(value) < target


def _run_setup_commands(spec: ScenarioSpec, *, project_root: Path, env: dict[str, str], before_group: bool) -> None:
    commands = spec.setup.before_group if before_group else spec.setup.before_each
    for command in commands:
        _run_shell_command(command, cwd=project_root, env=env)
    if before_group:
        for callable_path in spec.setup.python:
            _run_python_callable(callable_path, project_root=project_root, env=env)


def _run_warmup_once(
    spec: ScenarioSpec,
    *,
    executor: RequestExecutor,
) -> None:
    if spec.http is None:
        return
    for step in spec.requests:
        executor(
            spec.http.base_url,
            ScenarioRequestStep.model_validate(step.model_dump(by_alias=True, exclude_none=True)),
            spec.run.timeout_seconds,
        )


def _build_env(base_env: dict[str, str], project_root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update({str(key): str(value) for key, value in base_env.items()})
    env.setdefault("PYTHONPATH", str(project_root))
    if str(project_root) not in env["PYTHONPATH"].split(os.pathsep):
        env["PYTHONPATH"] = str(project_root) + os.pathsep + env["PYTHONPATH"]
    return env


def _run_shell_command(command: str, *, cwd: Path, env: dict[str, str]) -> None:
    args = shlex.split(command)
    completed = subprocess.run(args, cwd=str(cwd), env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            "setup command failed: "
            f"{command}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )


def _run_python_callable(callable_path: str, *, project_root: Path, env: dict[str, str]) -> None:
    module_name, sep, attr_name = callable_path.rpartition(".")
    if not sep:
        raise ValueError(f"setup.python entry must be a dotted callable path: {callable_path}")
    code = (
        "import importlib, sys\n"
        f"sys.path.insert(0, {str(project_root)!r})\n"
        f"module = importlib.import_module({module_name!r})\n"
        f"callable_obj = getattr(module, {attr_name!r})\n"
        "result = callable_obj()\n"
        "if hasattr(result, '__await__'):\n"
        "    import asyncio\n"
        "    asyncio.run(result)\n"
    )
    completed = subprocess.run([sys.executable, "-c", code], cwd=str(project_root), env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(
            "setup.python callable failed: "
            f"{callable_path}\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )


@contextmanager
def _managed_server(
    spec: ScenarioSpec,
    *,
    project_root: Path,
    env: dict[str, str],
    executor: RequestExecutor,
) -> Iterator[None]:
    if spec.server is None or spec.server.mode != "managed":
        yield
        return
    if spec.server.command is None:
        raise ValueError("server.command is required when server.mode is managed")
    command = shlex.split(spec.server.command)
    cwd = Path(spec.server.cwd or project_root)
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_healthcheck(spec, process=process, executor=executor)
        yield
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def _wait_for_healthcheck(spec: ScenarioSpec, *, process: subprocess.Popen[str], executor: RequestExecutor) -> None:
    if spec.http is None or spec.server is None or spec.server.healthcheck is None:
        return
    deadline = time.monotonic() + spec.server.ready_timeout_seconds
    health_step = ScenarioRequestStep(
        method=spec.server.healthcheck.method,
        path=spec.server.healthcheck.path,
    )
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"managed server exited before healthcheck was ready with code {process.returncode}")
        execution = executor(spec.http.base_url, health_step, spec.run.timeout_seconds)
        status_code = int(execution.get("status_code") or 0)
        if execution.get("error") is None and 200 <= status_code < 400:
            return
        time.sleep(0.5)
    raise TimeoutError(f"managed server did not become ready within {spec.server.ready_timeout_seconds} seconds")


def _scenario_target(spec: ScenarioSpec, project_root: Path) -> str:
    if spec.type == "http_replay":
        if spec.project.name:
            return spec.project.name
        if spec.http is not None and spec.http.base_url:
            return spec.http.base_url
        return str(spec.project.root)
    if spec.project.name:
        return spec.project.name
    return str(project_root)


def _resolved_profiler_name(profiler_name: str) -> str:
    normalized = profiler_name.strip().lower().replace("_", "-")
    aliases = {
        "pyspy": "py-spy",
        "py-spy": "py-spy",
        "memray": "memray",
    }
    return aliases.get(normalized, normalized)


def _group_timestamp_and_suffix() -> tuple[str, str]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = os.urandom(2).hex()
    return stamp, suffix


def _safe_run_key(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", value).strip("_")
    return slug or "scenario_group"
