from __future__ import annotations

from typing import Iterable


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def normalize(value: float, max_value: float) -> float:
    if max_value <= 0:
        return 0.0
    return clamp01(value / max_value)


def compute_hot_score(
    *,
    cpu_pct: float,
    wall_ms: float,
    alloc_mb: float,
    invocations: int,
    regression_delta_pct: float = 0.0,
    max_cpu_pct: float = 100.0,
    max_wall_ms: float = 200.0,
    max_alloc_mb: float = 256.0,
    max_invocations: int = 1000,
    max_regression_pct: float = 100.0,
) -> float:
    score = (
        0.35 * normalize(cpu_pct, max_cpu_pct)
        + 0.20 * normalize(wall_ms, max_wall_ms)
        + 0.15 * normalize(alloc_mb, max_alloc_mb)
        + 0.20 * normalize(max(regression_delta_pct, 0.0), max_regression_pct)
        + 0.10 * normalize(invocations, max_invocations)
    )
    return round(score * 100, 2)


def severity_from_score(score: float) -> str:
    if score >= 90:
        return "critical"
    if score >= 75:
        return "high"
    if score >= 50:
        return "medium"
    return "low"


def top_n(items: Iterable[dict], key: str, n: int = 10) -> list[dict]:
    return sorted(items, key=lambda x: x.get(key, 0), reverse=True)[:n]
