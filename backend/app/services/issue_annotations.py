from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timezone
from typing import Any

from backend.app.storage.run_store import RunStore

ANNOTATION_FILE = "normalized/issue_annotations.json"


def issue_key_from_issue(issue: dict[str, Any]) -> str:
    return issue_key_from_fields(
        issue_kind=str(issue.get("issue_kind") or ""),
        target_type=str(issue.get("target_type") or ""),
        target_ref=str(issue.get("target_ref") or ""),
    )


def issue_key_from_fields(*, issue_kind: str, target_type: str, target_ref: str) -> str:
    canonical_target_ref = target_ref.strip().replace("\\", "/")
    encoded_ref = base64.urlsafe_b64encode(canonical_target_ref.encode("utf-8")).decode("ascii").rstrip("=")
    digest = hashlib.sha1("|".join([issue_kind.strip(), target_type.strip(), canonical_target_ref]).encode("utf-8")).hexdigest()[:8]
    return f"issue:v1:{issue_kind.strip()}:{target_type.strip()}:{encoded_ref}:{digest}"


def list_annotated_issues(store: RunStore, run_id: str) -> list[dict[str, Any]]:
    issues = store.read_normalized_list(run_id, "issues.json")
    annotations = load_issue_annotations(store, run_id)
    enriched: list[dict[str, Any]] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        issue_key = issue_key_from_issue(issue)
        annotation = annotations.get(issue_key)
        enriched.append(
            {
                **issue,
                "issue_key": issue_key,
                "pinned": bool(annotation and annotation.get("pinned")),
                "annotation": annotation,
            }
        )
    return enriched


def list_issue_annotations(store: RunStore, run_id: str) -> list[dict[str, Any]]:
    annotations = load_issue_annotations(store, run_id)
    return sorted(
        annotations.values(),
        key=lambda item: (
            bool(item.get("pinned")),
            str(item.get("updated_at") or ""),
            str(item.get("issue_key") or ""),
        ),
        reverse=True,
    )


def load_issue_annotations(store: RunStore, run_id: str) -> dict[str, dict[str, Any]]:
    annotations = store.read_issue_annotations(run_id)
    if not isinstance(annotations, dict):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for issue_key, record in annotations.items():
        if isinstance(issue_key, str) and isinstance(record, dict):
            result[issue_key] = {
                "issue_key": issue_key,
                "issue_kind": record.get("issue_kind"),
                "target_type": record.get("target_type"),
                "target_ref": record.get("target_ref"),
                "note": str(record.get("note") or ""),
                "status": str(record.get("status") or "open"),
                "labels": [str(label) for label in record.get("labels") or []],
                "pinned": bool(record.get("pinned", False)),
                "created_at": record.get("created_at"),
                "updated_at": record.get("updated_at"),
            }
    return result


def update_issue_annotation(
    store: RunStore,
    run_id: str,
    issue_key: str,
    *,
    note: str | None = None,
    status: str | None = None,
    labels: list[str] | None = None,
    pinned: bool | None = None,
) -> dict[str, Any]:
    annotations = load_issue_annotations(store, run_id)
    issue = _find_issue_by_key(store.read_normalized_list(run_id, "issues.json"), issue_key)
    existing = annotations.get(issue_key)
    if issue is None and existing is None:
        raise KeyError(f"issue not found: {issue_key}")

    now = _now_iso()
    record = {
        "issue_key": issue_key,
        "issue_kind": issue.get("issue_kind") if issue else existing.get("issue_kind"),
        "target_type": issue.get("target_type") if issue else existing.get("target_type"),
        "target_ref": issue.get("target_ref") if issue else existing.get("target_ref"),
        "note": _coalesce_text(note, existing.get("note") if existing else ""),
        "status": _coalesce_text(status, existing.get("status") if existing else "open", default="open"),
        "labels": _coalesce_labels(labels, existing.get("labels") if existing else []),
        "pinned": bool(existing.get("pinned", False) if pinned is None else pinned),
        "created_at": existing.get("created_at") if existing else now,
        "updated_at": now,
    }
    annotations[issue_key] = record
    _persist_annotations(store, run_id, annotations)
    return record


def set_issue_pinned(store: RunStore, run_id: str, issue_key: str, pinned: bool) -> dict[str, Any]:
    annotations = load_issue_annotations(store, run_id)
    issue = _find_issue_by_key(store.read_normalized_list(run_id, "issues.json"), issue_key)
    existing = annotations.get(issue_key)
    if issue is None and existing is None:
        raise KeyError(f"issue not found: {issue_key}")

    now = _now_iso()
    record = {
        "issue_key": issue_key,
        "issue_kind": issue.get("issue_kind") if issue else existing.get("issue_kind"),
        "target_type": issue.get("target_type") if issue else existing.get("target_type"),
        "target_ref": issue.get("target_ref") if issue else existing.get("target_ref"),
        "note": existing.get("note", "") if existing else "",
        "status": existing.get("status", "open") if existing else "open",
        "labels": [str(label) for label in (existing.get("labels") if existing else []) or []],
        "pinned": bool(pinned),
        "created_at": existing.get("created_at") if existing else now,
        "updated_at": now,
    }
    annotations[issue_key] = record
    _persist_annotations(store, run_id, annotations)
    return record


def delete_issue_annotation(store: RunStore, run_id: str, issue_key: str) -> dict[str, Any]:
    annotations = load_issue_annotations(store, run_id)
    if issue_key not in annotations:
        raise KeyError(f"issue annotation not found: {issue_key}")
    deleted = annotations.pop(issue_key)
    _persist_annotations(store, run_id, annotations)
    return deleted


def _persist_annotations(store: RunStore, run_id: str, annotations: dict[str, dict[str, Any]]) -> None:
    store.write_json(run_id, ANNOTATION_FILE, annotations)
    store.write_artifact_manifest(run_id, {"normalized_files": store.list_existing_normalized_files(run_id)})


def _find_issue_by_key(issues: list[dict[str, Any]], issue_key: str) -> dict[str, Any] | None:
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if issue_key_from_issue(issue) == issue_key:
            return issue
    return None


def _coalesce_text(value: str | None, fallback: Any, *, default: str = "") -> str:
    if value is not None:
        return str(value)
    if isinstance(fallback, str):
        return fallback
    return default


def _coalesce_labels(value: list[str] | None, fallback: Any) -> list[str]:
    if value is not None:
        return [str(label) for label in value]
    if isinstance(fallback, list):
        return [str(label) for label in fallback]
    return []


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
