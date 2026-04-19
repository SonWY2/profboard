from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
import hashlib


@dataclass
class AdapterPlan:
    name: str
    command: list[str]
    output_path: Path
    notes: str


@dataclass
class NormalizedProfile:
    profiler_name: str
    summary: dict[str, Any]
    symbols: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    symbol_metrics: list[dict[str, Any]]
    line_metrics: list[dict[str, Any]]
    profile_samples: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    raw_metadata: dict[str, Any]


class ProfilerAdapter(Protocol):
    name: str
    supports_attach: bool

    def build_plan(self, **kwargs) -> AdapterPlan: ...

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile: ...


def safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def mb_from_bytes_or_mb(value: Any) -> float:
    number = safe_float(value)
    if number > 1024 * 1024:
        return round(number / (1024 * 1024), 4)
    return round(number, 4)


def symbol_id_for(profiler: str, qualname: str) -> str:
    digest = hashlib.sha1(f"{profiler}:{qualname}".encode("utf-8")).hexdigest()[:12]
    return f"{profiler}::sym::{digest}"


def make_symbol(
    *,
    profiler: str,
    name: str,
    qualname: str,
    file_path: str = "<unknown>",
    kind: str = "function",
    line_no: int = 1,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "symbol_id": symbol_id_for(profiler, qualname),
        "name": name or qualname,
        "qualname": qualname,
        "file_path": file_path or "<unknown>",
        "kind": kind,
        "start_line": max(1, safe_int(line_no, 1)),
        "end_line": max(1, safe_int(line_no, 1)),
        "tags": tags or [profiler],
    }


def issue_for_metric(
    *,
    run_id: str,
    issue_kind: str,
    target_type: str,
    target_ref: str,
    score: float,
    summary: str,
    evidence: dict[str, Any],
) -> dict[str, Any]:
    if score >= 90:
        severity = "critical"
    elif score >= 75:
        severity = "high"
    elif score >= 50:
        severity = "medium"
    else:
        severity = "low"
    return {
        "run_id": run_id,
        "issue_kind": issue_kind,
        "target_type": target_type,
        "target_ref": target_ref,
        "score": round(score, 2),
        "severity": severity,
        "summary": summary,
        "evidence": evidence,
    }
