from __future__ import annotations

from math import ceil
from typing import Any

from backend.app.services.scoring import compute_hot_score


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 4)
    if pct <= 0:
        return round(ordered[0], 4)
    if pct >= 100:
        return round(ordered[-1], 4)

    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = int(rank)
    upper = min(len(ordered) - 1, ceil(rank))
    if lower == upper:
        return round(ordered[lower], 4)
    fraction = rank - lower
    value = ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    return round(value, 4)


def build_route_metrics(
    profile_samples: list[dict[str, Any]],
    issues: list[dict[str, Any]] | None = None,
    *,
    scenario: str | None = None,
    source_profiler: str | None = None,
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    total_cpu = 0.0

    for sample in profile_samples:
        route = sample.get("route") or _route_from_stack(sample.get("stack") or [])
        if not route:
            continue

        route = str(route)
        entry = grouped.setdefault(
            route,
            {
                "route": route,
                "method": sample.get("method"),
                "request_count": 0,
                "wall_values": [],
                "cpu_value": 0.0,
                "alloc_value": 0.0,
                "sample_count": 0,
                "error_count": 0,
                "issue_count": 0,
                "issue_score": 0.0,
                "source_profiler": source_profiler or sample.get("source_profiler"),
                "scenario": scenario or sample.get("scenario"),
            },
        )

        profile_kind = str(sample.get("profile_kind") or "cpu")
        value = _safe_float(sample.get("value"))
        unit = str(sample.get("unit") or "").lower()
        entry["sample_count"] += 1

        if profile_kind == "wall":
            entry["request_count"] += 1
            entry["wall_values"].append(value)
        elif profile_kind == "cpu":
            entry["cpu_value"] += value
            total_cpu += value
        elif profile_kind == "alloc":
            if unit in {"mb", "mib"} or value <= 0:
                entry["alloc_value"] += value
            else:
                entry["alloc_value"] += value

        if entry.get("method") is None and sample.get("method") is not None:
            entry["method"] = sample.get("method")

        if entry.get("source_profiler") is None and sample.get("source_profiler") is not None:
            entry["source_profiler"] = sample.get("source_profiler")

        if entry.get("scenario") is None and sample.get("scenario") is not None:
            entry["scenario"] = sample.get("scenario")

    for issue in issues or []:
        route = _route_from_issue(issue)
        if not route:
            continue
        entry = grouped.setdefault(
            route,
            {
                "route": route,
                "method": None,
                "request_count": 0,
                "wall_values": [],
                "cpu_value": 0.0,
                "alloc_value": 0.0,
                "sample_count": 0,
                "error_count": 0,
                "issue_count": 0,
                "issue_score": 0.0,
                "source_profiler": source_profiler,
                "scenario": scenario,
            },
        )
        entry["issue_count"] += 1
        if _issue_has_explicit_route_evidence(issue):
            entry["error_count"] += 1

    metrics: list[dict[str, Any]] = []
    for route, entry in grouped.items():
        wall_values = entry["wall_values"]
        request_count = entry["request_count"] or len(wall_values) or entry["sample_count"]
        p50_ms = percentile(wall_values, 50.0)
        p95_ms = percentile(wall_values, 95.0)
        p99_ms = percentile(wall_values, 99.0)
        max_ms = round(max(wall_values), 4) if wall_values else 0.0
        wall_ms = round(sum(wall_values), 4)
        cpu_pct = round((entry["cpu_value"] / total_cpu * 100.0) if total_cpu else 0.0, 4)
        alloc_mb = round(entry["alloc_value"], 4)
        hot_score = compute_hot_score(
            cpu_pct=cpu_pct,
            wall_ms=p95_ms,
            alloc_mb=alloc_mb,
            invocations=int(request_count),
            regression_delta_pct=0.0,
        )
        metrics.append(
            {
                "route": route,
                "method": entry["method"],
                "request_count": int(request_count),
                "p50_ms": p50_ms,
                "p95_ms": p95_ms,
                "p99_ms": p99_ms,
                "max_ms": max_ms,
                "cpu_pct": cpu_pct,
                "wall_ms": wall_ms,
                "alloc_mb": alloc_mb,
                "sample_count": int(entry["sample_count"]),
                "error_count": int(entry["error_count"]),
                "issue_count": int(entry["issue_count"]),
                "hot_score": hot_score,
                "source_profiler": entry["source_profiler"] or source_profiler,
                "scenario": entry["scenario"] or scenario,
            }
        )

    metrics.sort(key=lambda item: (item["hot_score"], item["p95_ms"], item["request_count"]), reverse=True)
    return metrics


def _route_from_stack(stack: list[Any]) -> str | None:
    for frame in stack:
        text = str(frame)
        if text.startswith("request:"):
            route = text.removeprefix("request:").strip()
            return route or None
    return None


def _route_from_issue(issue: dict[str, Any]) -> str | None:
    evidence = issue.get("evidence") if isinstance(issue.get("evidence"), dict) else {}
    for key in ("route", "route_path"):
        if evidence.get(key):
            return str(evidence[key])

    target_ref = str(issue.get("target_ref") or "")
    if issue.get("target_type") == "route" and target_ref:
        return target_ref.split(" -> ", 1)[0].split(" ", 1)[0]
    return None


def _issue_has_explicit_route_evidence(issue: dict[str, Any]) -> bool:
    evidence = issue.get("evidence") if isinstance(issue.get("evidence"), dict) else {}
    return bool(evidence.get("route") or evidence.get("route_path"))


def summarize_route_metrics(route_metrics: list[dict[str, Any]]) -> dict[str, float]:
    if not route_metrics:
        return {"route_p95_ms": 0.0, "route_p50_ms": 0.0, "route_error_count": 0.0}
    return {
        "route_p95_ms": round(max(metric.get("p95_ms", 0.0) for metric in route_metrics), 4),
        "route_p50_ms": round(max(metric.get("p50_ms", 0.0) for metric in route_metrics), 4),
        "route_error_count": float(sum(metric.get("error_count", 0) for metric in route_metrics)),
    }
