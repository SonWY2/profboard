from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.schemas import ScenarioGroupRunResponse
from backend.app.services.profile_group_aggregation import (
    aggregate_symbol_metrics,
    build_profile_regression_issues,
    compute_stability_from_scores,
    run_score_from_symbol_metrics,
    select_outliers_from_scores,
    select_representative_run_from_symbols,
)
from backend.app.services.route_metrics import summarize_route_metrics
from backend.app.services.scenario_specs import validate_scenario_spec_path
from backend.app.services import scenario_group_runner as sgr
from backend.app.storage.run_store import RunStore


def reaggregate_scenario_group(store: RunStore, group_id: str) -> ScenarioGroupRunResponse:
    group = sgr.get_scenario_group(store, group_id)
    aggregate_run_id = _require_str(group.get("aggregate_run_id"), "scenario group is missing aggregate_run_id")
    scenario_path = _require_str(group.get("scenario_path"), "scenario group is missing scenario_path")
    resolved_path, spec = validate_scenario_spec_path(scenario_path)
    if spec.type not in {"http_replay", "pytest_profile"}:
        raise ValueError("scenario-groups/{group_id}/aggregate currently supports http_replay and pytest_profile scenario specs")
    if spec.type == "http_replay" and spec.http is None:
        raise ValueError("http section is required for http_replay")
    if spec.type == "pytest_profile" and (spec.command is None or not spec.command.run.strip()):
        raise ValueError("command.run is required for pytest_profile")

    child_run_ids = [run_id for run_id in group.get("child_run_ids", []) if isinstance(run_id, str) and run_id.strip()]
    if not child_run_ids:
        raise ValueError("scenario group has no child runs to aggregate")

    project_root = Path(spec.project.root).expanduser().resolve()
    target = str(group.get("target") or sgr._scenario_target(spec, project_root))
    created_at = str(group.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"))
    baseline_from_group = group.get("baseline_run_id")
    explicit_base_run_id = baseline_from_group if isinstance(baseline_from_group, str) and baseline_from_group.strip() else None
    baseline_run_id, baseline_selection = sgr._resolve_group_baseline(
        store,
        spec=spec,
        aggregate_run_id=aggregate_run_id,
        target=target,
        explicit_base_run_id=explicit_base_run_id,
        created_at=created_at,
    )

    child_summaries = [sgr._read_summary(store, run_id) for run_id in child_run_ids]
    child_route_metrics = [sgr._read_route_metrics(store, run_id) for run_id in child_run_ids]
    child_symbol_metrics = [sgr._read_symbol_metrics(store, run_id) for run_id in child_run_ids]
    child_profile_samples: list[dict[str, Any]] = []
    child_issues: list[dict[str, Any]] = []
    group_child_statuses = group.get("child_run_statuses")
    child_statuses = [
        "success" if str(status) in {"success", "created"} else str(status)
        for status in group_child_statuses
        if isinstance(status, str)
    ] if isinstance(group_child_statuses, list) else []
    if len(child_statuses) != len(child_run_ids):
        child_statuses = []
        for run_id in child_run_ids:
            meta = store.read_json_optional(run_id, "meta.json", {})
            if not isinstance(meta, dict):
                meta = {}
            status = str(meta.get("run_status") or "success")
            child_statuses.append("success" if status in {"success", "created"} else status)
    for run_id in child_run_ids:
        child_profile_samples.extend(sgr._read_profile_samples(store, run_id))
        child_issues.extend(sgr._read_issues(store, run_id, run_id_override=aggregate_run_id))

    aggregate_route_metrics: list[dict[str, Any]] = []
    aggregate_symbol_metrics_list: list[dict[str, Any]] = []
    aggregate_issues = sgr._dedupe_issues(child_issues)
    aggregate_run_status = "success"
    if spec.type == "http_replay":
        aggregate_route_metrics = sgr._aggregate_route_metrics(
            child_route_metrics,
            scenario=spec.id,
            strategy=spec.aggregate.strategy,
        )
        if baseline_run_id is not None:
            baseline_route_metrics = store.read_json_optional(baseline_run_id, "normalized/route_metrics.json", [])
            aggregate_issues.extend(
                sgr._merge_issues(
                    sgr._build_regression_issues(
                        run_id=aggregate_run_id,
                        route_metrics=aggregate_route_metrics,
                        base_route_metrics=baseline_route_metrics,
                    ),
                    run_id=aggregate_run_id,
                    source_run_id=aggregate_run_id,
                )
            )
        aggregate_issues = sgr._dedupe_issues(aggregate_issues)
        representative_run_id = sgr._select_representative_run(child_run_ids, child_route_metrics, aggregate_route_metrics)
        outlier_run_ids = sgr._select_outliers(
            child_run_ids,
            child_route_metrics,
            drop_highest=spec.aggregate.drop_highest,
            drop_lowest=spec.aggregate.drop_lowest,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        stability = sgr._compute_stability(child_route_metrics, threshold_cv=spec.aggregate.noisy_threshold_cv)
        summary = {
            "cpu_total_pct": sgr._aggregate_float_values(
                [float(summary.get("cpu_total_pct", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "peak_alloc_mb": sgr._aggregate_float_values(
                [float(summary.get("peak_alloc_mb", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "p95_ms": _p95_from_route_metrics(aggregate_route_metrics),
            "total_issues": len(aggregate_issues),
        }
    else:
        aggregate_symbol_metrics_list = aggregate_symbol_metrics(
            child_symbol_metrics,
            strategy=spec.aggregate.strategy,
        )
        target_summary = {
            "cpu_total_pct": sgr._aggregate_float_values(
                [float(summary.get("cpu_total_pct", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "peak_alloc_mb": sgr._aggregate_float_values(
                [float(summary.get("peak_alloc_mb", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
            "p95_ms": sgr._aggregate_float_values(
                [float(summary.get("p95_ms", 0.0)) for summary in child_summaries],
                spec.aggregate.strategy,
            ),
        }
        if baseline_run_id is not None:
            baseline_summary = store.read_json_optional(baseline_run_id, "normalized/summary.json", {})
            aggregate_issues.extend(
                sgr._merge_issues(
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
        aggregate_issues = sgr._dedupe_issues(aggregate_issues)
        representative_run_id = select_representative_run_from_symbols(
            child_run_ids,
            child_symbol_metrics,
            aggregate_symbol_metrics_list,
        )
        child_scores = [run_score_from_symbol_metrics(metrics) for metrics in child_symbol_metrics]
        outlier_run_ids = select_outliers_from_scores(
            child_run_ids,
            child_scores,
            drop_highest=spec.aggregate.drop_highest,
            drop_lowest=spec.aggregate.drop_lowest,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        stability = compute_stability_from_scores(
            child_scores,
            threshold_cv=spec.aggregate.noisy_threshold_cv,
        )
        if any(status != "success" for status in child_statuses):
            stability = "failed"
            aggregate_run_status = "failed"
        summary = {
            "cpu_total_pct": target_summary["cpu_total_pct"],
            "peak_alloc_mb": target_summary["peak_alloc_mb"],
            "p95_ms": target_summary["p95_ms"],
            "total_issues": len(aggregate_issues),
        }

    existing_meta = store.read_json_optional(aggregate_run_id, "meta.json", {})
    if not isinstance(existing_meta, dict):
        existing_meta = {}
    meta = {
        **existing_meta,
        "run_id": aggregate_run_id,
        "label": f"{spec.id} aggregate",
        "created_at": created_at,
        "scenario": spec.id,
        "scenario_id": spec.id,
        "scenario_type": spec.type,
        "scenario_path": str(resolved_path),
        "target": target,
        "git_sha": existing_meta.get("git_sha"),
        "baseline_of": baseline_run_id,
        "repo_root": str(project_root),
        "tools_used": _merge_tools_used(existing_meta.get("tools_used")),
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
        **group,
        "group_id": group_id,
        "aggregate_run_id": aggregate_run_id,
        "scenario_id": spec.id,
        "scenario_type": spec.type,
        "scenario_path": str(resolved_path),
        "target": target,
        "created_at": created_at,
        "project_root": str(project_root),
        "child_run_count": len(child_run_ids),
        "repeat_count": group.get("repeat_count", spec.run.repeats),
        "warmup_count": group.get("warmup_count", spec.run.warmup),
        "aggregate_strategy": spec.aggregate.strategy,
        "baseline_run_id": baseline_run_id,
        "baseline_selection": baseline_selection.model_dump() if baseline_selection is not None else None,
        "child_run_ids": child_run_ids,
        "child_run_statuses": child_statuses,
        "representative_run_id": representative_run_id,
        "outlier_run_ids": outlier_run_ids,
        "stability": stability,
        "child_summaries": child_summaries,
        "aggregate_summary": summary,
        "aggregate_route_metrics": aggregate_route_metrics,
        "aggregate_symbol_metrics": aggregate_symbol_metrics_list,
        "reaggregated_at": created_at,
    }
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
                "aggregate_run_id": aggregate_run_id,
                "scenario_id": spec.id,
                "scenario_type": spec.type,
                "scenario_path": str(resolved_path),
                "repeat_count": group_artifact["repeat_count"],
                "warmup_count": group_artifact["warmup_count"],
                "aggregate_strategy": spec.aggregate.strategy,
                "outlier_run_ids": outlier_run_ids,
                "child_run_ids": child_run_ids,
                "child_run_statuses": child_statuses,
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
        status="updated",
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


def _merge_tools_used(tools_used: Any) -> list[str]:
    tools = list(tools_used) if isinstance(tools_used, list) else []
    if "scenario_group_runner" not in tools:
        tools.append("scenario_group_runner")
    return tools


def _p95_from_route_metrics(route_metrics: list[dict[str, Any]]) -> float:
    if not route_metrics:
        return 0.0
    return float(summarize_route_metrics(route_metrics).get("route_p95_ms", 0.0))


def _require_str(value: Any, error: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(error)
    return value
