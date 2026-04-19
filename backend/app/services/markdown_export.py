from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.app.services.baselines import resolve_baseline_for_compare
from backend.app.services.compare import compare_runs
from backend.app.services.git_diff import build_git_diff_summary
from backend.app.services.issue_annotations import list_annotated_issues
from backend.app.services.route_metrics import build_route_metrics
from backend.app.storage.run_store import RunStore

REPORT_PATH = "artifacts/reports/profboard-summary.md"


def export_markdown_report(
    store: RunStore,
    run_id: str,
    *,
    base_run_id: str | None = None,
    include_annotations: bool = True,
    include_unpinned_issues: bool = True,
    max_issues: int = 10,
) -> dict[str, Any]:
    if not store.exists(run_id):
        raise FileNotFoundError(f"run not found: {run_id}")
    if base_run_id is not None and not store.exists(base_run_id):
        raise FileNotFoundError(f"base run not found: {base_run_id}")

    meta = _read_dict(store, run_id, "meta.json")
    summary = _read_dict(store, run_id, "normalized/summary.json")
    symbols = store.read_normalized_list(run_id, "symbols.json")
    symbol_metrics = store.read_normalized_list(run_id, "symbol_metrics.json")
    raw_issues = store.read_normalized_list(run_id, "issues.json")
    issues = list_annotated_issues(store, run_id)
    if not include_annotations:
        issues = [{k: v for k, v in item.items() if k != "annotation"} for item in issues]
    if not include_unpinned_issues:
        issues = [item for item in issues if item.get("pinned")]
    pinned_issues = [item for item in issues if item.get("pinned")]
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
    git_diff = store.read_json_optional(run_id, "normalized/git_diff.json", {})
    if not isinstance(git_diff, dict) or not git_diff:
        git_diff = build_git_diff_summary(
            store,
            run_id,
            base_run_id=selection.base_run_id if selection.selected else base_run_id,
            persist=False,
        ).model_dump()

    if selection.selected and selection.base_run_id:
        compare_result = compare_runs(
            base_summary=_read_dict(store, selection.base_run_id, "normalized/summary.json"),
            target_summary=summary,
            base_symbol_metrics=store.read_normalized_list(selection.base_run_id, "normalized/symbol_metrics.json"),
            target_symbol_metrics=symbol_metrics,
            base_issues=store.read_normalized_list(selection.base_run_id, "normalized/issues.json"),
            target_issues=raw_issues,
            symbols=symbols,
        )

    sections = ["run", "summary"]
    if compare_result is not None:
        sections.append("baseline_compare")
    if pinned_issues:
        sections.append("pinned_issues")
    sections.append("top_issues")
    if compare_result is not None:
        sections.append("top_regressions")
    sections.extend(["route_metrics", "artifacts"])

    markdown = _render_markdown(
        run_id=run_id,
        meta=meta,
        summary=summary,
        issues=issues,
        pinned_issues=pinned_issues,
        route_metrics=route_metrics,
        baseline_selection=selection.model_dump(),
        compare_result=compare_result,
        manifest=store.read_artifact_manifest(run_id),
        git_diff=git_diff,
        max_issues=max_issues,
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
            "role": "markdown_export",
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
        "route_metric_count": len(route_metrics),
        "sections": sections,
    }


def _render_markdown(
    *,
    run_id: str,
    meta: dict[str, Any],
    summary: dict[str, Any],
    issues: list[dict[str, Any]],
    pinned_issues: list[dict[str, Any]],
    route_metrics: list[dict[str, Any]],
    baseline_selection: dict[str, Any],
    compare_result: dict[str, Any] | None,
    manifest: dict[str, Any],
    git_diff: dict[str, Any],
    max_issues: int,
) -> str:
    lines: list[str] = [f"# ProfBoard Report: {run_id}", ""]
    lines.extend(
        [
            "## Run",
            f"- Label: {meta.get('label', run_id)}",
            f"- Created at: {meta.get('created_at', '')}",
            f"- Scenario: {meta.get('scenario') or 'n/a'}",
            f"- Target: {meta.get('target') or 'n/a'}",
            f"- Git SHA: {meta.get('git_sha') or 'n/a'}",
        ]
    )
    if git_diff.get("computed"):
        lines.append(f"- Git diff: {git_diff.get('changed_file_count', 0)} files, {git_diff.get('changed_symbol_count', 0)} symbols")
    lines.append("")

    lines.extend(["## Summary", _markdown_table(["Metric", "Value"], _summary_rows(summary)), ""])

    if compare_result is not None:
        lines.extend(
            [
                "## Baseline Compare",
                _markdown_table(["Field", "Delta"], _compare_summary_rows(compare_result["summary"])),
                "",
            ]
        )

    if pinned_issues:
        lines.extend(["## Pinned Issues", _markdown_table(["Pinned", "Kind", "Target", "Score", "Status", "Note", "Tags"], _issue_rows(pinned_issues, max_issues=max_issues, include_annotations=True)), ""])

    lines.extend(["## Top Issues", _markdown_table(["Pinned", "Kind", "Target", "Score", "Status", "Note", "Tags"], _issue_rows(issues, max_issues=max_issues, include_annotations=True)), ""])

    if compare_result is not None:
        lines.extend(
            [
                "## Top Regressions",
                _markdown_table(["Type", "Name", "Delta"], _regression_rows(compare_result, max_issues=max_issues)),
                "",
            ]
        )

    lines.extend(["## Route Metrics", _markdown_table(["Route", "P95 ms", "Request Count", "Hot Score"], _route_rows(route_metrics, max_issues=max_issues)), ""])

    lines.extend(["## Artifacts", _markdown_table(["Path", "Kind", "Role", "Content Type"], _artifact_rows(manifest)), ""])
    return "\n".join(lines).rstrip() + "\n"


def _summary_rows(summary: dict[str, Any]) -> list[list[str]]:
    return [
        ["CPU total %", _fmt(summary.get("cpu_total_pct"))],
        ["Peak alloc MB", _fmt(summary.get("peak_alloc_mb"))],
        ["P95 ms", _fmt(summary.get("p95_ms"))],
        ["Total issues", _fmt(summary.get("total_issues"))],
    ]


def _compare_summary_rows(summary: dict[str, Any]) -> list[list[str]]:
    return [
        ["CPU delta %", _fmt(summary.get("cpu_total_delta_pct"))],
        ["Peak alloc delta MB", _fmt(summary.get("alloc_peak_delta_mb"))],
        ["P95 delta ms", _fmt(summary.get("p95_delta_ms"))],
        ["Issue count delta", _fmt(summary.get("issue_count_delta"))],
    ]


def _issue_rows(
    issues: list[dict[str, Any]],
    *,
    max_issues: int,
    include_annotations: bool,
) -> list[list[str]]:
    rows: list[list[str]] = []
    ordered = sorted(
        issues,
        key=lambda item: (
            bool(item.get("pinned")),
            float(item.get("score", 0.0) or 0.0),
        ),
        reverse=True,
    )[:max_issues]
    for issue in ordered:
        annotation = issue.get("annotation") if isinstance(issue.get("annotation"), dict) else {}
        tags = annotation.get("labels") or []
        if include_annotations and not tags and issue.get("annotation") is None:
            tags = []
        rows.append(
            [
                "yes" if issue.get("pinned") else "no",
                _escape_md(issue.get("issue_kind")),
                _escape_md(issue.get("target_ref")),
                _fmt(issue.get("score")),
                _escape_md(annotation.get("status") or ""),
                _escape_md(annotation.get("note") or ""),
                _escape_md(", ".join(str(tag) for tag in tags)),
            ]
        )
    return rows


def _regression_rows(compare_result: dict[str, Any], *, max_issues: int) -> list[list[str]]:
    rows: list[list[str]] = []
    symbol_regressions = [item for item in compare_result.get("symbol_deltas", []) if float(item.get("hot_score_delta", 0.0) or 0.0) > 0]
    issue_regressions = [item for item in compare_result.get("issue_deltas", []) if float(item.get("score_delta", 0.0) or 0.0) > 0]
    for item in symbol_regressions[:max_issues]:
        rows.append(["symbol", _escape_md(item.get("symbol_name")), _fmt(item.get("hot_score_delta"))])
    for item in issue_regressions[:max_issues]:
        rows.append(["issue", _escape_md(item.get("target_ref")), _fmt(item.get("score_delta"))])
    return rows or [["n/a", "No positive regressions", "0"]]


def _route_rows(route_metrics: list[dict[str, Any]], *, max_issues: int) -> list[list[str]]:
    ordered = sorted(route_metrics, key=lambda item: float(item.get("hot_score", 0.0) or 0.0), reverse=True)[:max_issues]
    return [
        [
            _escape_md(item.get("route")),
            _fmt(item.get("p95_ms")),
            _fmt(item.get("request_count")),
            _fmt(item.get("hot_score")),
        ]
        for item in ordered
    ] or [["n/a", "0", "0", "0"]]


def _artifact_rows(manifest: dict[str, Any]) -> list[list[str]]:
    rows = []
    for item in manifest.get("artifacts", []) or []:
        if not isinstance(item, dict):
            continue
        rows.append(
            [
                _escape_md(item.get("path")),
                _escape_md(item.get("kind")),
                _escape_md(item.get("role")),
                _escape_md(item.get("content_type")),
            ]
        )
    raw_path = manifest.get("raw_artifact_path")
    source_path = manifest.get("source_artifact_path")
    if raw_path:
        rows.append([_escape_md(raw_path), "raw_path", "input", _escape_md(manifest.get("profiler"))])
    if source_path:
        rows.append([_escape_md(source_path), "source_path", "input", ""])
    return rows or [["n/a", "n/a", "n/a", "n/a"]]


def _markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        rows = [["n/a" for _ in headers]]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        padded = row + [""] * (len(headers) - len(row))
        lines.append("| " + " | ".join(padded[: len(headers)]) + " |")
    return "\n".join(lines)


def _escape_md(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def _fmt(value: Any) -> str:
    try:
        return f"{float(value):.2f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return _escape_md(value)


def _read_dict(store: RunStore, run_id: str, filename: str) -> dict[str, Any]:
    data = store.read_json(run_id, filename)
    return data if isinstance(data, dict) else {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
