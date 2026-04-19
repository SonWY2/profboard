from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Literal

from backend.app.config import DEFAULT_BASELINE
from backend.app.schemas import BaselineSelection
from backend.app.storage.run_store import RunStore


def resolve_baseline(
    store: RunStore,
    target_run_id: str,
    base_run_id: str | None = None,
) -> BaselineSelection:
    return _resolve_baseline(store, target_run_id=target_run_id, explicit_base_run_id=base_run_id)


def resolve_baseline_for_compare(
    store: RunStore,
    target_run_id: str,
    base_run_id: str | None = None,
) -> BaselineSelection:
    return _resolve_baseline(store, target_run_id=target_run_id, explicit_base_run_id=base_run_id)


def resolve_compare_base_run_id(
    store: RunStore,
    target_run_id: str,
    explicit_base_run_id: str | None = None,
) -> str | None:
    return resolve_baseline_for_compare(store, target_run_id, explicit_base_run_id).base_run_id


def _resolve_baseline(
    store: RunStore,
    target_run_id: str,
    explicit_base_run_id: str | None = None,
) -> BaselineSelection:
    if not store.exists(target_run_id):
        return _selection(
            target_run_id=target_run_id,
            base_run_id=None,
            selected=False,
            selected_by="none",
            baseline_selection="unresolved",
            reason="target run not found",
            baseline_reason="target run not found",
        )

    target_meta = _read_run_meta(store, target_run_id)
    target_created_at = _parse_created_at(target_meta.get("created_at"))
    target_scenario = target_meta.get("scenario")
    target_target = target_meta.get("target")
    older_candidates = _older_candidates(store, target_run_id=target_run_id, target_created_at=target_created_at)

    if explicit_base_run_id is not None:
        if explicit_base_run_id == target_run_id:
            return _selection(
                target_run_id=target_run_id,
                base_run_id=None,
                selected=False,
                selected_by="none",
                baseline_selection="unresolved",
                reason="explicit base_run_id references target run",
                baseline_reason="explicit base_run_id references target run",
                matched_fields=["base_run_id"],
                candidate_run_ids=[],
                candidates=[],
            )
        if store.exists(explicit_base_run_id):
            return _selection(
                target_run_id=target_run_id,
                base_run_id=explicit_base_run_id,
                selected=True,
                selected_by="explicit",
                baseline_selection="explicit",
                reason="explicit base_run_id provided",
                baseline_reason="explicit base_run_id provided",
                matched_fields=["base_run_id"],
                candidate_run_ids=[explicit_base_run_id],
                candidates=[_candidate_for_run(store, explicit_base_run_id)],
            )
        return _selection(
            target_run_id=target_run_id,
            base_run_id=None,
            selected=False,
            selected_by="none",
            baseline_selection="unresolved",
            reason="explicit base_run_id not found",
            baseline_reason="explicit base_run_id not found",
            matched_fields=["base_run_id"],
            candidate_run_ids=[],
            candidates=[],
        )

    baseline_of = target_meta.get("baseline_of")
    if isinstance(baseline_of, str) and baseline_of and baseline_of != target_run_id and store.exists(baseline_of):
        return _selection(
            target_run_id=target_run_id,
            base_run_id=baseline_of,
            selected=True,
            selected_by="target_baseline_of",
            baseline_selection="auto",
            reason="target meta baseline_of",
            baseline_reason="target meta baseline_of",
            matched_fields=["baseline_of"],
            candidate_run_ids=[baseline_of],
            candidates=[_candidate_for_run(store, baseline_of)],
        )

    scenario_candidate = _select_same_scenario_candidate(
        older_candidates,
        target_scenario=target_scenario,
        target_target=target_target,
    )
    if scenario_candidate is not None:
        matched_fields = ["scenario"]
        if target_target is not None:
            matched_fields.append("target")
        return _selection(
            target_run_id=target_run_id,
            base_run_id=scenario_candidate["run_id"],
            selected=True,
            selected_by="scenario_target",
            baseline_selection="auto",
            reason="matched most recent older run with same scenario and compatible target",
            baseline_reason="matched most recent older run with same scenario and compatible target",
            matched_fields=matched_fields,
            candidate_run_ids=[candidate["run_id"] for candidate in older_candidates],
            candidates=older_candidates,
        )

    default_baseline = os.getenv("PROFBOARD_DEFAULT_BASELINE", DEFAULT_BASELINE)
    if default_baseline and default_baseline != target_run_id and store.exists(default_baseline):
        return _selection(
            target_run_id=target_run_id,
            base_run_id=default_baseline,
            selected=True,
            selected_by="default_baseline",
            baseline_selection="auto",
            reason="matched PROFBOARD_DEFAULT_BASELINE",
            baseline_reason="matched PROFBOARD_DEFAULT_BASELINE",
            matched_fields=["default_baseline"],
            candidate_run_ids=[candidate["run_id"] for candidate in older_candidates],
            candidates=[_candidate_for_run(store, default_baseline)],
        )

    latest_older = older_candidates[0] if older_candidates else None
    if latest_older is not None:
        return _selection(
            target_run_id=target_run_id,
            base_run_id=latest_older["run_id"],
            selected=True,
            selected_by="latest_older",
            baseline_selection="auto",
            reason="selected most recent older run",
            baseline_reason="selected most recent older run",
            matched_fields=["created_at"],
            candidate_run_ids=[candidate["run_id"] for candidate in older_candidates],
            candidates=older_candidates,
        )

    return _selection(
        target_run_id=target_run_id,
        base_run_id=None,
        selected=False,
        selected_by="none",
        baseline_selection="unresolved",
        reason="no baseline candidates found",
        baseline_reason="no baseline candidates found",
        candidate_run_ids=[],
        candidates=[],
    )


def _selection(
    *,
    target_run_id: str,
    base_run_id: str | None,
    selected: bool,
    selected_by: Literal["explicit", "target_baseline_of", "scenario_target", "default_baseline", "latest_older", "none"],
    baseline_selection: Literal["explicit", "auto", "unresolved"],
    reason: str,
    baseline_reason: str,
    matched_fields: list[str] | None = None,
    candidate_run_ids: list[str] | None = None,
    candidates: list[dict[str, Any]] | None = None,
) -> BaselineSelection:
    return BaselineSelection(
        target_run_id=target_run_id,
        base_run_id=base_run_id,
        baseline_selection=baseline_selection,
        baseline_reason=baseline_reason,
        selected=selected,
        selected_by=selected_by,
        reason=reason,
        matched_fields=matched_fields or [],
        candidate_run_ids=candidate_run_ids or [],
        candidates=candidates or [],
    )


def _read_run_meta(store: RunStore, run_id: str) -> dict[str, Any]:
    meta = store.read_json(run_id, "meta.json")
    return meta if isinstance(meta, dict) else {}


def _candidate_for_run(store: RunStore, run_id: str) -> dict[str, Any]:
    meta = _read_run_meta(store, run_id)
    return {
        "run_id": run_id,
        "created_at": meta.get("created_at"),
        "scenario": meta.get("scenario"),
        "target": meta.get("target"),
        "baseline_of": meta.get("baseline_of"),
    }


def _older_candidates(store: RunStore, target_run_id: str, target_created_at: datetime) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for meta in store.list_runs():
        run_id = meta.get("run_id")
        if not isinstance(run_id, str) or run_id == target_run_id:
            continue
        if not _is_older_than_target(meta, target_created_at):
            continue
        candidates.append(
            {
                "run_id": run_id,
                "created_at": meta.get("created_at"),
                "scenario": meta.get("scenario"),
                "target": meta.get("target"),
                "baseline_of": meta.get("baseline_of"),
            }
        )
    return candidates


def _select_same_scenario_candidate(
    candidates: list[dict[str, Any]],
    *,
    target_scenario: Any,
    target_target: Any,
) -> dict[str, Any] | None:
    for candidate in candidates:
        if candidate.get("scenario") != target_scenario:
            continue
        if target_target is not None and candidate.get("target") != target_target:
            continue
        return candidate
    return None


def _parse_created_at(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        return datetime.min
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min
    if parsed.tzinfo is None:
        return parsed
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)


def _is_older_than_target(meta: dict[str, Any], target_created_at: datetime) -> bool:
    return _parse_created_at(meta.get("created_at")) < target_created_at
