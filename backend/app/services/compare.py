from __future__ import annotations

from typing import Any

from backend.app.services.issue_annotations import issue_key_from_fields


def _index_by(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    return {str(item.get(key)): item for item in items}


def compare_runs(
    *,
    base_summary: dict[str, Any],
    target_summary: dict[str, Any],
    base_symbol_metrics: list[dict[str, Any]],
    target_symbol_metrics: list[dict[str, Any]],
    base_issues: list[dict[str, Any]],
    target_issues: list[dict[str, Any]],
    symbols: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base_idx = _index_by(base_symbol_metrics, "symbol_id")
    target_idx = _index_by(target_symbol_metrics, "symbol_id")
    symbol_name_idx = {s["symbol_id"]: s.get("qualname", s["symbol_id"]) for s in (symbols or [])}

    all_ids = sorted(set(base_idx) | set(target_idx))
    symbol_deltas: list[dict[str, Any]] = []
    for symbol_id in all_ids:
        b = base_idx.get(symbol_id, {})
        t = target_idx.get(symbol_id, {})
        delta = {
            "symbol_id": symbol_id,
            "symbol_name": symbol_name_idx.get(symbol_id, symbol_id),
            "cpu_pct_delta": round(float(t.get("cpu_pct", 0.0)) - float(b.get("cpu_pct", 0.0)), 2),
            "wall_ms_delta": round(float(t.get("wall_ms", 0.0)) - float(b.get("wall_ms", 0.0)), 2),
            "alloc_mb_delta": round(float(t.get("alloc_mb", 0.0)) - float(b.get("alloc_mb", 0.0)), 2),
            "hot_score_delta": round(float(t.get("hot_score", 0.0)) - float(b.get("hot_score", 0.0)), 2),
        }
        symbol_deltas.append(delta)

    def _issue_identity(issue: dict[str, Any]) -> str:
        issue_kind = str(issue.get("issue_kind") or "").strip()
        target_type = str(issue.get("target_type") or "").strip()
        target_ref = str(issue.get("target_ref") or "").strip()
        return "::".join([issue_kind, target_type, target_ref])

    def _issue_key(issue: dict[str, Any]) -> str:
        issue_key = issue.get("issue_key")
        if isinstance(issue_key, str) and issue_key.strip():
            return issue_key.strip()
        return issue_key_from_fields(
            issue_kind=str(issue.get("issue_kind") or ""),
            target_type=str(issue.get("target_type") or ""),
            target_ref=str(issue.get("target_ref") or ""),
        )

    base_issue_idx = {_issue_identity(x): x for x in base_issues}
    target_issue_idx = {_issue_identity(x): x for x in target_issues}
    all_issue_keys = sorted(set(base_issue_idx) | set(target_issue_idx))
    issue_deltas: list[dict[str, Any]] = []
    for k in all_issue_keys:
        b = base_issue_idx.get(k, {})
        t = target_issue_idx.get(k, {})
        issue = t or b
        issue_deltas.append(
            {
                "issue_key": _issue_key(issue),
                "issue_kind": str(issue.get("issue_kind") or ""),
                "target_type": str(issue.get("target_type") or ""),
                "target_ref": str(t.get("target_ref") or b.get("target_ref") or ""),
                "base_score": round(float(b.get("score", 0.0)), 2),
                "target_score": round(float(t.get("score", 0.0)), 2),
                "score_delta": round(float(t.get("score", 0.0)) - float(b.get("score", 0.0)), 2),
            }
        )

    summary = {
        "cpu_total_delta_pct": round(float(target_summary.get("cpu_total_pct", 0.0)) - float(base_summary.get("cpu_total_pct", 0.0)), 2),
        "alloc_peak_delta_mb": round(float(target_summary.get("peak_alloc_mb", 0.0)) - float(base_summary.get("peak_alloc_mb", 0.0)), 2),
        "p95_delta_ms": round(float(target_summary.get("p95_ms", 0.0)) - float(base_summary.get("p95_ms", 0.0)), 2),
        "issue_count_delta": round(float(target_summary.get("total_issues", 0.0)) - float(base_summary.get("total_issues", 0.0)), 2),
    }
    symbol_deltas.sort(key=lambda x: abs(x["hot_score_delta"]), reverse=True)
    issue_deltas.sort(key=lambda x: abs(x["score_delta"]), reverse=True)
    return {
        "summary": summary,
        "symbol_deltas": symbol_deltas,
        "issue_deltas": issue_deltas,
    }
