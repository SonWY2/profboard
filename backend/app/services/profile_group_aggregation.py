from __future__ import annotations

from statistics import mean, median, pstdev
from typing import Any

from backend.app.services.scoring import compute_hot_score, severity_from_score


def aggregate_symbol_metrics(
    child_symbol_metrics: list[list[dict[str, Any]]],
    *,
    strategy: str,
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for symbol_metrics in child_symbol_metrics:
        for metric in symbol_metrics:
            symbol_id = str(metric.get("symbol_id") or "").strip()
            if not symbol_id:
                continue
            entry = grouped.setdefault(
                symbol_id,
                {
                    "symbol_id": symbol_id,
                    "name": metric.get("name"),
                    "qualname": metric.get("qualname"),
                    "file_path": metric.get("file_path"),
                    "kind": metric.get("kind"),
                    "cpu_values": [],
                    "wall_values": [],
                    "alloc_values": [],
                    "invocation_values": [],
                    "hot_values": [],
                },
            )
            if entry.get("name") is None and metric.get("name") is not None:
                entry["name"] = metric.get("name")
            if entry.get("qualname") is None and metric.get("qualname") is not None:
                entry["qualname"] = metric.get("qualname")
            if entry.get("file_path") is None and metric.get("file_path") is not None:
                entry["file_path"] = metric.get("file_path")
            if entry.get("kind") is None and metric.get("kind") is not None:
                entry["kind"] = metric.get("kind")
            entry["cpu_values"].append(float(metric.get("cpu_pct", 0.0)))
            entry["wall_values"].append(float(metric.get("wall_ms", 0.0)))
            entry["alloc_values"].append(float(metric.get("alloc_mb", 0.0)))
            entry["invocation_values"].append(int(metric.get("invocations", 0)))
            entry["hot_values"].append(float(metric.get("hot_score", 0.0)))

    aggregate: list[dict[str, Any]] = []
    for symbol_id, entry in grouped.items():
        cpu_pct = _aggregate_float_values(entry["cpu_values"], strategy)
        wall_ms = _aggregate_float_values(entry["wall_values"], strategy)
        alloc_mb = _aggregate_float_values(entry["alloc_values"], strategy)
        hot_score = _aggregate_float_values(entry["hot_values"], strategy)
        aggregate.append(
            {
                "symbol_id": symbol_id,
                "name": entry.get("name"),
                "qualname": entry.get("qualname"),
                "file_path": entry.get("file_path"),
                "kind": entry.get("kind"),
                "cpu_pct": round(cpu_pct, 4),
                "wall_ms": round(wall_ms, 4),
                "alloc_mb": round(alloc_mb, 4),
                "invocations": int(sum(entry["invocation_values"])),
                "hot_score": round(hot_score, 4),
            }
        )
    aggregate.sort(key=lambda item: (item["hot_score"], item["cpu_pct"], item["wall_ms"]), reverse=True)
    return aggregate


def select_representative_run_from_symbols(
    child_run_ids: list[str],
    child_symbol_metrics: list[list[dict[str, Any]]],
    aggregate_symbol_metrics: list[dict[str, Any]],
) -> str | None:
    if not child_run_ids:
        return None
    aggregate_by_symbol = {metric["symbol_id"]: metric for metric in aggregate_symbol_metrics}
    scores: list[tuple[float, str]] = []
    for run_id, symbol_metrics in zip(child_run_ids, child_symbol_metrics):
        score = 0.0
        for metric in symbol_metrics:
            symbol_id = metric.get("symbol_id")
            if not isinstance(symbol_id, str):
                continue
            aggregate_metric = aggregate_by_symbol.get(symbol_id)
            if aggregate_metric is None:
                continue
            score += abs(float(metric.get("hot_score", 0.0)) - float(aggregate_metric.get("hot_score", 0.0)))
        scores.append((score, run_id))
    scores.sort(key=lambda item: (item[0], item[1]))
    return scores[0][1] if scores else None


def select_outliers_from_scores(
    child_run_ids: list[str],
    scores: list[float],
    *,
    drop_highest: int,
    drop_lowest: int,
    threshold_cv: float,
) -> list[str]:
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


def compute_stability_from_scores(scores: list[float], *, threshold_cv: float) -> str:
    if len(scores) < 2:
        return "insufficient_samples"
    avg = mean(scores)
    if avg <= 0:
        return "insufficient_samples"
    deviation = pstdev(scores)
    return "noisy" if deviation / avg > threshold_cv else "stable"


def build_profile_regression_issues(
    *,
    run_id: str,
    target_summary: dict[str, Any],
    base_summary: dict[str, Any],
    target_ref: str,
    stability: str | None = None,
) -> list[dict[str, Any]]:
    issue_specs = (
        ("cpu_total_pct", "profile_cpu_regression", 5.0, 10.0),
        ("peak_alloc_mb", "profile_memory_regression", 5.0, 10.0),
        ("p95_ms", "profile_latency_regression", 10.0, 20.0),
    )
    issues: list[dict[str, Any]] = []
    for metric_name, issue_kind, abs_threshold, pct_threshold in issue_specs:
        base_value = float(base_summary.get(metric_name, 0.0))
        target_value = float(target_summary.get(metric_name, 0.0))
        delta_value = round(target_value - base_value, 4)
        if delta_value <= 0:
            continue
        delta_pct = round((delta_value / base_value * 100.0) if base_value > 0 else 100.0, 4)
        if delta_value < abs_threshold and delta_pct < pct_threshold:
            continue
        score = compute_hot_score(
            cpu_pct=float(target_summary.get("cpu_total_pct", 0.0)),
            wall_ms=float(target_summary.get("p95_ms", 0.0)),
            alloc_mb=float(target_summary.get("peak_alloc_mb", 0.0)),
            invocations=1,
            regression_delta_pct=delta_pct,
        )
        severity = severity_from_score(score)
        evidence: dict[str, Any] = {
            "metric": metric_name,
            "base_value": base_value,
            "target_value": target_value,
            "delta_value": delta_value,
            "delta_pct": delta_pct,
        }
        if stability == "noisy":
            evidence["comparison_confidence"] = "low"
            if severity in {"high", "critical"}:
                severity = "medium"
        issues.append(
            {
                "run_id": run_id,
                "issue_kind": issue_kind,
                "target_type": "module",
                "target_ref": target_ref,
                "score": score,
                "severity": severity,
                "summary": f"{metric_name} regression +{delta_value:.2f} ({delta_pct:.1f}%)",
                "evidence": evidence,
            }
        )
    return issues


def run_score_from_symbol_metrics(symbol_metrics: list[dict[str, Any]]) -> float:
    if not symbol_metrics:
        return 0.0
    return float(median([float(metric.get("hot_score", 0.0)) for metric in symbol_metrics]))


def _aggregate_float_values(values: list[float], strategy: str) -> float:
    if not values:
        return 0.0
    if strategy == "mean":
        return round(float(mean(values)), 4)
    return round(float(median(values)), 4)
