from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.app.services.baselines import resolve_baseline_for_compare
from backend.app.services.compare import compare_runs
from backend.app.services.issue_annotations import list_annotated_issues
from backend.app.services.route_metrics import build_route_metrics
from backend.app.storage.run_store import RunStore

REPORT_PATH = "artifacts/reports/profboard-pr-comment.md"


def export_pr_comment_summary(
    store: RunStore,
    run_id: str,
    *,
    base_run_id: str | None = None,
    include_annotations: bool = True,
    include_unpinned_issues: bool = True,
    max_issues: int = 5,
    max_routes: int = 3,
    max_regressions: int = 5,
    regression_only: bool = True,
    max_route_metrics: int | None = None,
) -> dict[str, Any]:
    if not store.exists(run_id):
        raise FileNotFoundError(f"run not found: {run_id}")
    if max_route_metrics is not None:
        max_routes = max_route_metrics

    meta = _read_dict(store, run_id, "meta.json")
    summary = store.read_normalized_dict(run_id, "summary.json")
    symbols = store.read_normalized_list(run_id, "symbols.json")
    symbol_metrics = store.read_normalized_list(run_id, "symbol_metrics.json")
    raw_issues = store.read_normalized_list(run_id, "issues.json")
    issues = list_annotated_issues(store, run_id)
    if not include_annotations:
        issues = [{k: v for k, v in item.items() if k != "annotation"} for item in issues]
    if not include_unpinned_issues:
        issues = [item for item in issues if item.get("pinned")]

    route_metrics = store.read_normalized_list(run_id, "route_metrics.json")
    if not route_metrics:
        route_metrics = build_route_metrics(
            store.read_normalized_list(run_id, "profile_samples.json"),
            raw_issues,
            scenario=meta.get("scenario"),
            source_profiler=meta.get("tools_used", [None])[0],
        )

    selection = resolve_baseline_for_compare(store, target_run_id=run_id, base_run_id=base_run_id)
    compare_result: dict[str, Any] | None = None
    if selection.selected and selection.base_run_id:
        compare_result = compare_runs(
            base_summary=store.read_normalized_dict(selection.base_run_id, "summary.json"),
            target_summary=summary,
            base_symbol_metrics=store.read_normalized_list(selection.base_run_id, "symbol_metrics.json"),
            target_symbol_metrics=symbol_metrics,
            base_issues=store.read_normalized_list(selection.base_run_id, "issues.json"),
            target_issues=raw_issues,
            symbols=symbols,
        )

    issues = _filter_regression_issues(
        issues,
        compare_result=compare_result,
        regression_only=regression_only,
    )
    pinned_issues = [item for item in issues if item.get("pinned")]
    sections = ["run", "summary"]
    if compare_result is not None:
        sections.append("baseline_compare")
    if compare_result is not None:
        sections.append("top_regressions")
    sections.append("top_issues")
    sections.append("route_metrics")

    rendered_route_metrics = route_metrics[:max_routes]
    markdown = _render_pr_comment(
        run_id=run_id,
        meta=meta,
        summary=summary,
        issues=issues,
        route_metrics=rendered_route_metrics,
        compare_result=compare_result,
        baseline_selection=selection.model_dump(),
        max_issues=max_issues,
        max_regressions=max_regressions,
        regression_only=regression_only,
    )

    artifact_path = store.write_text(run_id, REPORT_PATH, markdown)
    generated_at = _now_iso()
    manifest = store.read_artifact_manifest(run_id)
    artifacts = [
        item
        for item in manifest.get("artifacts", [])
        if isinstance(item, dict) and item.get("path") != str(artifact_path)
    ]
    artifacts.append(
        {
            "path": str(artifact_path),
            "kind": "report",
            "profiler": None,
            "role": "pr_comment_export",
            "content_type": "text/markdown",
            "size_bytes": artifact_path.stat().st_size if artifact_path.exists() else None,
        }
    )
    store.write_artifact_manifest(
        run_id,
        {
            **manifest,
            "artifacts": artifacts,
            "generated_at": generated_at,
            "normalized_files": store.list_existing_normalized_files(run_id),
        },
    )

    return {
        "run_id": run_id,
        "artifact_path": str(artifact_path),
        "manifest_path": str(store.run_dir(run_id) / "artifacts" / "manifest.json"),
        "content_type": "text/markdown",
        "size_bytes": artifact_path.stat().st_size if artifact_path.exists() else 0,
        "generated_at": generated_at,
        "markdown": markdown,
        "base_run_id": selection.base_run_id,
        "baseline_selection": selection.model_dump(),
        "compare_summary": compare_result["summary"] if compare_result else None,
        "issue_count": len(issues),
        "pinned_issue_count": len(pinned_issues),
        "route_metric_count": len(rendered_route_metrics),
        "sections": sections,
    }


def _render_pr_comment(
    *,
    run_id: str,
    meta: dict[str, Any],
    summary: dict[str, Any],
    issues: list[dict[str, Any]],
    route_metrics: list[dict[str, Any]],
    compare_result: dict[str, Any] | None,
    baseline_selection: dict[str, Any],
    max_issues: int,
    max_regressions: int,
    regression_only: bool,
) -> str:
    title = meta.get("label") or run_id
    lines = [f"## ProfBoard: {_clean(title)}", ""]
    lines.extend(
        [
            f"- Run: `{_clean(run_id)}`",
            f"- Scenario: {_clean(meta.get('scenario') or 'n/a')}",
            f"- Target: {_clean(meta.get('target') or 'n/a')}",
            f"- CPU total: {_fmt(summary.get('cpu_total_pct'))}% | P95: {_fmt(summary.get('p95_ms'))} ms | Peak alloc: {_fmt(summary.get('peak_alloc_mb'))} MB | Issues: {_fmt(summary.get('total_issues'))}",
        ]
    )
    if compare_result is None:
        lines.append(f"- Baseline: not resolved ({_clean(baseline_selection.get('reason') or 'none')})")
    lines.append("")

    if compare_result is not None:
        lines.extend(["### Baseline Compare", _markdown_table(["Metric", "Delta"], _compare_summary_rows(compare_result["summary"])), ""])

    if compare_result is not None:
        lines.extend(["### Top Regressions"])
        lines.extend(_regression_lines(compare_result, max_items=max_regressions, regression_only=regression_only))
        lines.append("")

    lines.extend(["### Top Issues"])
    lines.extend(_issue_lines(issues, max_issues=max_issues))
    lines.append("")

    lines.extend(["### Route Metrics", _markdown_table(["Route", "P95 ms", "Requests", "Hot Score"], _route_rows(route_metrics, max_items=len(route_metrics) or 1)), ""])
    return "\n".join(lines).rstrip() + "\n"


def _compare_summary_rows(summary: dict[str, Any]) -> list[list[str]]:
    return [
        ["CPU delta %", _fmt(summary.get("cpu_total_delta_pct"))],
        ["Peak alloc delta MB", _fmt(summary.get("alloc_peak_delta_mb"))],
        ["P95 delta ms", _fmt(summary.get("p95_delta_ms"))],
        ["Issue count delta", _fmt(summary.get("issue_count_delta"))],
    ]


def _issue_lines(issues: list[dict[str, Any]], *, max_issues: int) -> list[str]:
    ordered = sorted(
        issues,
        key=lambda item: (
            bool(item.get("pinned")),
            float(item.get("score", 0.0) or 0.0),
        ),
        reverse=True,
    )[:max_issues]
    if not ordered:
        return ["- No issues reported."]

    lines: list[str] = []
    for issue in ordered:
        annotation = issue.get("annotation") if isinstance(issue.get("annotation"), dict) else {}
        pinned = " pinned" if issue.get("pinned") else ""
        note = ""
        if annotation:
            status = annotation.get("status") or "open"
            note_text = annotation.get("note") or ""
            labels = ", ".join(str(label) for label in annotation.get("labels") or [])
            annotation_parts = [f"status: {_clean(status)}"]
            if note_text:
                annotation_parts.append(f"note: {_clean(note_text)}")
            if labels:
                annotation_parts.append(f"labels: {_clean(labels)}")
            note = f" ({'; '.join(annotation_parts)})"
        lines.append(
            "- "
            f"[{_clean(issue.get('severity') or 'medium')}{pinned}] "
            f"{_clean(issue.get('summary') or issue.get('issue_kind') or 'issue')} "
            f"`{_clean(issue.get('target_ref') or 'n/a')}` "
            f"score {_fmt(issue.get('score'))}"
            f"{note}"
        )
    return lines


def _regression_lines(compare_result: dict[str, Any], *, max_items: int, regression_only: bool) -> list[str]:
    rows: list[tuple[float, str]] = []
    for item in compare_result.get("symbol_deltas", []):
        delta = float(item.get("hot_score_delta", 0.0) or 0.0)
        if delta > 0 or not regression_only:
            sign = "+" if delta >= 0 else ""
            rows.append((abs(delta), f"- Symbol `{_clean(item.get('symbol_name') or item.get('symbol_id') or 'n/a')}` hot score {sign}{_fmt(delta)}"))
    for item in compare_result.get("issue_deltas", []):
        delta = float(item.get("score_delta", 0.0) or 0.0)
        if delta > 0 or not regression_only:
            sign = "+" if delta >= 0 else ""
            rows.append((abs(delta), f"- Issue `{_clean(item.get('target_ref') or 'n/a')}` score {sign}{_fmt(delta)}"))
    rows.sort(key=lambda row: row[0], reverse=True)
    fallback = "- No regressions found." if not regression_only else "- No positive regressions."
    return [line for _, line in rows[:max_items]] or [fallback]


def _filter_regression_issues(
    issues: list[dict[str, Any]],
    *,
    compare_result: dict[str, Any] | None,
    regression_only: bool,
) -> list[dict[str, Any]]:
    if not regression_only or compare_result is None:
        return issues

    positive_issue_keys = {
        str(item.get("issue_key"))
        for item in compare_result.get("issue_deltas", [])
        if float(item.get("score_delta", 0.0) or 0.0) > 0 and str(item.get("issue_key") or "").strip()
    }
    if not positive_issue_keys:
        return [item for item in issues if item.get("pinned")]

    return [item for item in issues if item.get("pinned") or item.get("issue_key") in positive_issue_keys]


def _route_rows(route_metrics: list[dict[str, Any]], *, max_items: int) -> list[list[str]]:
    ordered = sorted(route_metrics, key=lambda item: float(item.get("hot_score", 0.0) or 0.0), reverse=True)[:max_items]
    return [
        [
            _clean(item.get("route") or "n/a"),
            _fmt(item.get("p95_ms")),
            _fmt(item.get("request_count")),
            _fmt(item.get("hot_score")),
        ]
        for item in ordered
    ] or [["n/a", "0", "0", "0"]]


def _markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        rows = [["n/a" for _ in headers]]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        padded = row + [""] * (len(headers) - len(row))
        lines.append("| " + " | ".join(_escape_table(cell) for cell in padded[: len(headers)]) + " |")
    return "\n".join(lines)


def _escape_table(value: Any) -> str:
    return _clean(value).replace("|", "\\|")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\n", " ").strip()


def _fmt(value: Any) -> str:
    try:
        return f"{float(value):.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return _clean(value)


def _read_dict(store: RunStore, run_id: str, filename: str) -> dict[str, Any]:
    data = store.read_json(run_id, filename)
    return data if isinstance(data, dict) else {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
