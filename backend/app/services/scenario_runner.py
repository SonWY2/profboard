from __future__ import annotations

import json as json_module
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.app.schemas import ScenarioRequestStep, ScenarioRunRequest
from backend.app.services.route_metrics import build_route_metrics, summarize_route_metrics
from backend.app.services.scoring import compute_hot_score, severity_from_score
from backend.app.storage.run_store import RunStore
from backend.app.utils.route_labels import normalize_route_label, route_label_from_headers, route_label_from_path


RequestExecutor = Callable[[str, ScenarioRequestStep, int], dict[str, Any]]


def run_scenario(
    store: RunStore,
    req: ScenarioRunRequest,
    *,
    request_executor: RequestExecutor | None = None,
) -> dict[str, Any]:
    if not req.requests:
        raise ValueError("scenario request list cannot be empty")
    if req.base_run_id is not None and not store.exists(req.base_run_id):
        raise FileNotFoundError(f"baseline run not found: {req.base_run_id}")

    executor = request_executor or execute_http_request
    scenario = req.scenario or "request_replay"
    target = req.target or req.base_url
    run_id = req.run_id or _generate_run_id("scenario")
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    request_records: list[dict[str, Any]] = []
    response_records: list[dict[str, Any]] = []
    profile_samples: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    attempt_index = 0
    for repeat_index in range(req.repeat):
        for request_index, step in enumerate(req.requests):
            attempt_index += 1
            execution = executor(req.base_url, step, req.timeout_seconds)
            route = _route_from_execution(execution, step=step)
            request_url = execution.get("url") or _join_url(req.base_url, step.path)

            request_records.append(
                {
                    "attempt_index": attempt_index,
                    "repeat_index": repeat_index,
                    "request_index": request_index,
                    "method": step.method,
                    "path": step.path,
                    "route": route,
                    "url": request_url,
                    "headers": step.headers,
                    "json": step.json_body,
                    "body": step.body,
                }
            )
            response_records.append(
                {
                    "attempt_index": attempt_index,
                    "repeat_index": repeat_index,
                    "request_index": request_index,
                    "method": step.method,
                    "path": step.path,
                    "route": route,
                    "url": request_url,
                    "status_code": execution.get("status_code"),
                    "duration_ms": execution.get("duration_ms", 0.0),
                    "response_headers": execution.get("response_headers", {}),
                    "response_body": execution.get("response_body", ""),
                    "error": execution.get("error"),
                }
            )
            profile_samples.append(
                {
                    "profile_kind": "wall",
                    "stack": [f"request:{route}", f"{step.method} {route}"],
                    "value": execution.get("duration_ms", 0.0),
                    "unit": "ms",
                    "route": route,
                    "method": step.method,
                    "scenario": scenario,
                    "source_profiler": "scenario_runner",
                    "request_index": request_index,
                    "attempt_index": attempt_index,
                    "repeat_index": repeat_index,
                    "status_code": execution.get("status_code"),
                }
            )

            status_code = int(execution.get("status_code") or 0)
            error_text = execution.get("error")
            if status_code >= 400 or error_text:
                score = 95.0 if status_code >= 500 or error_text else 75.0
                issues.append(
                    {
                        "run_id": run_id,
                        "issue_kind": "request_failure",
                        "target_type": "route",
                        "target_ref": route,
                        "score": score,
                        "severity": severity_from_score(score),
                        "summary": _failure_summary(step.method, route, status_code, error_text),
                        "evidence": {
                            "method": step.method,
                            "route": route,
                            "status_code": status_code,
                            "duration_ms": execution.get("duration_ms", 0.0),
                            "error": error_text,
                        },
                    }
                )

    preliminary_route_metrics = build_route_metrics(
        profile_samples,
        issues,
        scenario=scenario,
        source_profiler="scenario_runner",
    )
    if req.base_run_id is not None:
        issues.extend(
            _build_regression_issues(
                run_id=run_id,
                route_metrics=preliminary_route_metrics,
                base_route_metrics=store.read_json_optional(req.base_run_id, "normalized/route_metrics.json", []),
            )
        )

    route_metrics = build_route_metrics(
        profile_samples,
        issues,
        scenario=scenario,
        source_profiler="scenario_runner",
    )
    summary = {
        "cpu_total_pct": 0.0,
        "peak_alloc_mb": 0.0,
        "p95_ms": summarize_route_metrics(route_metrics).get("route_p95_ms", 0.0),
        "total_issues": len(issues),
    }
    meta = {
        "run_id": run_id,
        "label": req.label or run_id,
        "created_at": created_at,
        "scenario": scenario,
        "target": target,
        "git_sha": None,
        "baseline_of": req.base_run_id,
        "tools_used": ["scenario_runner"],
    }

    store.write_run(
        run_id,
        meta=meta,
        summary=summary,
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        route_metrics=route_metrics,
        profile_samples=profile_samples,
        issues=issues,
    )

    artifacts_dir = store.run_dir(run_id) / "artifacts" / "scenario"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    requests_path = artifacts_dir / "requests.jsonl"
    responses_path = artifacts_dir / "responses.jsonl"
    _write_jsonl(requests_path, request_records)
    _write_jsonl(responses_path, response_records)

    normalized_files = store.list_existing_normalized_files(run_id)
    manifest_path = store.write_artifact_manifest(
        run_id,
        {
            "manifest_version": 1,
            "profiler": "scenario_runner",
            "raw_artifact_path": str(requests_path),
            "source_artifact_path": None,
            "raw_metadata": {
                "base_url": req.base_url,
                "scenario": scenario,
                "target": target,
                "repeat": req.repeat,
                "request_count": len(req.requests),
                "attempt_count": attempt_index,
                "base_run_id": req.base_run_id,
            },
            "artifacts": [
                {
                    "path": str(requests_path),
                    "kind": "raw",
                    "profiler": "scenario_runner",
                    "role": "requests",
                    "content_type": "application/jsonl",
                    "size_bytes": requests_path.stat().st_size,
                },
                {
                    "path": str(responses_path),
                    "kind": "raw",
                    "profiler": "scenario_runner",
                    "role": "responses",
                    "content_type": "application/jsonl",
                    "size_bytes": responses_path.stat().st_size,
                },
                *[
                    {
                        "path": path,
                        "kind": "normalized",
                        "profiler": "scenario_runner",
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

    return {
        "run_id": run_id,
        "status": "created",
        "baseline_run_id": req.base_run_id,
        "request_count": len(req.requests),
        "attempt_count": attempt_index,
        "route_metric_count": len(route_metrics),
        "issue_count": len(issues),
        "artifact_paths": [str(requests_path), str(responses_path), str(manifest_path)],
    }


def execute_http_request(base_url: str, step: ScenarioRequestStep, timeout_seconds: int) -> dict[str, Any]:
    url = _join_url(base_url, step.path)
    headers = {str(key): str(value) for key, value in step.headers.items()}
    data: bytes | None = None
    if step.json_body is not None:
        data = json_module.dumps(step.json_body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif step.body is not None:
        data = step.body.encode("utf-8")

    request = urllib.request.Request(url, data=data, method=step.method.upper())
    for key, value in headers.items():
        request.add_header(key, value)

    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            response_body = response.read()
            duration_ms = round((time.perf_counter() - started) * 1000.0, 4)
            response_headers = dict(response.headers.items())
            return {
                "url": url,
                "status_code": response.getcode(),
                "duration_ms": duration_ms,
                "response_headers": response_headers,
                "response_body": response_body.decode("utf-8", errors="replace"),
                "error": None,
                "route": route_label_from_headers(response_headers),
            }
    except urllib.error.HTTPError as exc:
        response_body = exc.read()
        duration_ms = round((time.perf_counter() - started) * 1000.0, 4)
        response_headers = dict(exc.headers.items()) if exc.headers else {}
        return {
            "url": url,
            "status_code": exc.code,
            "duration_ms": duration_ms,
            "response_headers": response_headers,
            "response_body": response_body.decode("utf-8", errors="replace"),
            "error": None,
            "route": route_label_from_headers(response_headers),
        }
    except Exception as exc:  # pragma: no cover - defensive network failure path
        duration_ms = round((time.perf_counter() - started) * 1000.0, 4)
        return {
            "url": url,
            "status_code": 0,
            "duration_ms": duration_ms,
            "response_headers": {},
            "response_body": "",
            "error": str(exc),
        }


def _build_regression_issues(
    *,
    run_id: str,
    route_metrics: list[dict[str, Any]],
    base_route_metrics: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    base_idx = {str(metric.get("route")): metric for metric in base_route_metrics if metric.get("route")}
    issues: list[dict[str, Any]] = []
    for metric in route_metrics:
        route = str(metric.get("route") or "")
        if not route:
            continue
        base = base_idx.get(route)
        if not base:
            continue
        base_p95 = float(base.get("p95_ms", 0.0))
        target_p95 = float(metric.get("p95_ms", 0.0))
        delta_ms = round(target_p95 - base_p95, 4)
        if delta_ms <= 0:
            continue
        delta_pct = round((delta_ms / base_p95 * 100.0) if base_p95 > 0 else 100.0, 4)
        if delta_ms < 5.0 and delta_pct < 10.0:
            continue
        score = compute_hot_score(
            cpu_pct=float(metric.get("cpu_pct", 0.0)),
            wall_ms=target_p95,
            alloc_mb=float(metric.get("alloc_mb", 0.0)),
            invocations=int(metric.get("request_count", 0)),
            regression_delta_pct=delta_pct,
        )
        issues.append(
            {
                "run_id": run_id,
                "issue_kind": "request_regression",
                "target_type": "route",
                "target_ref": route,
                "score": score,
                "severity": severity_from_score(score),
                "summary": f"{route} p95 regression +{delta_ms:.2f}ms ({delta_pct:.1f}%)",
                "evidence": {
                    "route": route,
                    "method": metric.get("method"),
                    "base_p95_ms": base_p95,
                    "target_p95_ms": target_p95,
                    "delta_ms": delta_ms,
                    "delta_pct": delta_pct,
                    "request_count": metric.get("request_count", 0),
                },
            }
        )
    return issues


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json_module.dumps(row, ensure_ascii=False))
            handle.write("\n")


def _route_from_execution(execution: dict[str, Any], *, step: ScenarioRequestStep) -> str:
    execution_route = normalize_route_label(execution.get("route"))
    if execution_route:
        return execution_route

    header_route = route_label_from_headers(execution.get("response_headers"))
    if header_route:
        return header_route

    if step.route is not None:
        return step.route

    return route_label_from_path(step.path)


def _join_url(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def _failure_summary(method: str, route: str, status_code: int, error: str | None) -> str:
    if error:
        return f"{method} {route} failed: {error}"
    return f"{method} {route} returned {status_code}"


def _generate_run_id(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    suffix = secrets.token_hex(2)
    return f"{prefix}_{stamp}_{suffix}"
