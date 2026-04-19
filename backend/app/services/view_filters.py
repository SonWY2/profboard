from __future__ import annotations

from typing import Any


MEMORY_ISSUE_KINDS = {"alloc_spike", "leak_risk", "line_hotspot"}
LEAK_ONLY_ISSUE_KINDS = {"leak_risk"}
COMPARE_REGRESSION_METRICS = ("hot_score_delta", "cpu_pct_delta", "wall_ms_delta", "alloc_mb_delta")


def collect_line_memory_files(
    line_metrics: list[dict[str, Any]],
    issues: list[dict[str, Any]] | None = None,
) -> list[str]:
    files: set[str] = set()
    for row in line_metrics:
        file_path = _normalize_file_path(row.get("file_path"))
        if file_path:
            files.add(file_path)
    for issue in issues or []:
        if str(issue.get("issue_kind") or "") not in MEMORY_ISSUE_KINDS:
            continue
        file_path = _issue_file_path(issue)
        if file_path:
            files.add(file_path)
    return sorted(files)


def filter_line_metrics(
    line_metrics: list[dict[str, Any]],
    *,
    selected_files: list[str] | None = None,
    leak_only: bool = False,
) -> list[dict[str, Any]]:
    normalized_selected = _normalize_selected_files(selected_files)
    filtered: list[dict[str, Any]] = []
    for row in line_metrics:
        if not _row_matches_files(row.get("file_path"), normalized_selected):
            continue
        if leak_only and _safe_float(row.get("leak_score")) <= 0.0:
            continue
        filtered.append(row)
    return filtered


def filter_memory_issues(
    issues: list[dict[str, Any]],
    *,
    selected_files: list[str] | None = None,
    leak_only: bool = False,
) -> list[dict[str, Any]]:
    normalized_selected = _normalize_selected_files(selected_files)
    filtered: list[dict[str, Any]] = []
    for issue in issues:
        issue_kind = str(issue.get("issue_kind") or "")
        if issue_kind not in MEMORY_ISSUE_KINDS:
            continue
        if leak_only and issue_kind not in LEAK_ONLY_ISSUE_KINDS:
            continue
        if normalized_selected and not _row_matches_files(_issue_file_path(issue), normalized_selected):
            continue
        filtered.append(issue)
    return filtered


def filter_compare_symbol_deltas(
    symbol_deltas: list[dict[str, Any]],
    *,
    regression_only: bool = False,
) -> list[dict[str, Any]]:
    if not regression_only:
        return list(symbol_deltas)
    return [row for row in symbol_deltas if _is_symbol_regression(row)]


def filter_compare_issue_deltas(
    issue_deltas: list[dict[str, Any]],
    *,
    regression_only: bool = False,
) -> list[dict[str, Any]]:
    if not regression_only:
        return list(issue_deltas)
    return [row for row in issue_deltas if _is_issue_regression(row)]


def _normalize_selected_files(selected_files: list[str] | None) -> list[str]:
    files: list[str] = []
    for path in selected_files or []:
        normalized = _normalize_file_path(path)
        if normalized and normalized not in files:
            files.append(normalized)
    return files


def _row_matches_files(file_path: Any, selected_files: list[str]) -> bool:
    normalized = _normalize_file_path(file_path)
    if not selected_files:
        return True
    if not normalized:
        return False
    return any(_path_matches(normalized, candidate) for candidate in selected_files)


def _issue_file_path(issue: dict[str, Any]) -> str | None:
    evidence = issue.get("evidence")
    if isinstance(evidence, dict):
        for key in ("file_path", "path", "source_path"):
            value = evidence.get(key)
            if isinstance(value, str) and value.strip():
                return _normalize_file_path(value)

    target_ref = str(issue.get("target_ref") or "").strip()
    if not target_ref:
        return None

    for separator in ("::", ":"):
        if separator in target_ref and ".py" in target_ref:
            return _normalize_file_path(target_ref.split(separator, 1)[0])
    return None


def _is_symbol_regression(row: dict[str, Any]) -> bool:
    return any(_safe_float(row.get(metric)) > 0.0 for metric in COMPARE_REGRESSION_METRICS)


def _is_issue_regression(row: dict[str, Any]) -> bool:
    return _safe_float(row.get("score_delta")) > 0.0 or _safe_float(row.get("target_score")) > _safe_float(row.get("base_score"))


def _normalize_file_path(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    normalized = value.replace("\\", "/").strip()
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized.strip("/")


def _path_matches(left: str, right: str) -> bool:
    left_norm = _normalize_file_path(left)
    right_norm = _normalize_file_path(right)
    if not left_norm or not right_norm:
        return False
    return (
        left_norm == right_norm
        or left_norm.endswith(f"/{right_norm}")
        or right_norm.endswith(f"/{left_norm}")
    )


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
