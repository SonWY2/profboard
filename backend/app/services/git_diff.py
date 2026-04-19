from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from backend.app.schemas import GitChangedFile, GitDiffSummary
from backend.app.services.baselines import resolve_baseline_for_compare
from backend.app.storage.run_store import RunStore


def build_git_diff_summary(
    store: RunStore,
    run_id: str,
    *,
    base_run_id: str | None = None,
    repo_root: str | Path | None = None,
    persist: bool = True,
) -> GitDiffSummary:
    if not store.exists(run_id):
        raise FileNotFoundError(f"run not found: {run_id}")

    target_meta = _read_meta(store, run_id)
    selected_base_run_id, selection_reason = _resolve_base_run_id(store, run_id, base_run_id, target_meta)
    base_meta = _read_meta(store, selected_base_run_id) if selected_base_run_id and store.exists(selected_base_run_id) else {}
    resolved_repo_root = _resolve_repo_root(repo_root, target_meta, base_meta)

    head_sha = _first_string(target_meta.get("git_head_sha"), target_meta.get("git_sha"))
    base_sha = _first_string(base_meta.get("git_head_sha"), base_meta.get("git_sha"))
    if base_sha is None:
        base_sha = _first_string(target_meta.get("git_base_sha"))

    if resolved_repo_root is None:
        summary = _empty_summary(
            run_id=run_id,
            base_run_id=selected_base_run_id,
            repo_root=None,
            base_sha=base_sha,
            head_sha=head_sha,
            reason=_join_reason(selection_reason, "repo_root not configured"),
        )
        return _persist_if_requested(store, run_id, summary, persist)

    repo_root_path = resolved_repo_root.expanduser().resolve(strict=False)
    if not _is_git_repo(repo_root_path):
        summary = _empty_summary(
            run_id=run_id,
            base_run_id=selected_base_run_id,
            repo_root=str(repo_root_path),
            base_sha=base_sha,
            head_sha=head_sha,
            reason=_join_reason(selection_reason, f"not a git repository: {repo_root_path}"),
        )
        return _persist_if_requested(store, run_id, summary, persist)

    if head_sha is None:
        summary = _empty_summary(
            run_id=run_id,
            base_run_id=selected_base_run_id,
            repo_root=str(repo_root_path),
            base_sha=base_sha,
            head_sha=None,
            reason=_join_reason(selection_reason, "target git sha missing"),
        )
        return _persist_if_requested(store, run_id, summary, persist)

    if base_sha is None:
        summary = _empty_summary(
            run_id=run_id,
            base_run_id=selected_base_run_id,
            repo_root=str(repo_root_path),
            base_sha=None,
            head_sha=head_sha,
            reason=_join_reason(selection_reason, "baseline git sha missing"),
        )
        return _persist_if_requested(store, run_id, summary, persist)

    changed_files = _compute_changed_files(repo_root_path, base_sha=base_sha, head_sha=head_sha)
    symbols = store.read_normalized_list(run_id, "symbols.json")
    changed_symbol_ids, changed_symbol_qualnames = _match_changed_symbols(symbols, changed_files)
    changed_file_paths = [item.path for item in changed_files]

    summary = GitDiffSummary(
        run_id=run_id,
        base_run_id=selected_base_run_id,
        repo_root=str(repo_root_path),
        base_sha=base_sha,
        head_sha=head_sha,
        computed=True,
        reason=selection_reason or "git diff computed",
        changed_files=changed_files,
        changed_file_paths=changed_file_paths,
        changed_symbol_ids=changed_symbol_ids,
        changed_symbol_qualnames=changed_symbol_qualnames,
        changed_file_count=len(changed_files),
        changed_symbol_count=len(changed_symbol_ids),
    )
    return _persist_if_requested(store, run_id, summary, persist and base_run_id is None)


def _resolve_base_run_id(
    store: RunStore,
    run_id: str,
    base_run_id: str | None,
    target_meta: dict[str, Any],
) -> tuple[str | None, str]:
    if base_run_id is not None:
        if base_run_id == run_id:
            return None, "explicit base_run_id references target run"
        return base_run_id, "explicit base_run_id provided"

    selection = resolve_baseline_for_compare(store, target_run_id=run_id, base_run_id=None)
    if selection.selected and selection.base_run_id:
        return selection.base_run_id, selection.reason or selection.baseline_reason or "baseline selected"

    fallback_base_sha = _first_string(target_meta.get("git_base_sha"))
    if fallback_base_sha:
        return None, "target git_base_sha/git_head_sha"

    return None, selection.reason or selection.baseline_reason or "no baseline selected"


def _compute_changed_files(repo_root: Path, *, base_sha: str, head_sha: str) -> list[GitChangedFile]:
    name_status = _run_git(repo_root, "diff", "--name-status", "-M", "-C", base_sha, head_sha)
    numstat = _run_git(repo_root, "diff", "--numstat", "-M", "-C", base_sha, head_sha)
    size_map = _parse_numstat(numstat)
    changed_files = _parse_name_status(name_status)
    for item in changed_files:
        additions, deletions = size_map.get(item.path, (0, 0))
        item.additions = additions
        item.deletions = deletions
    return changed_files


def _parse_name_status(stdout: str) -> list[GitChangedFile]:
    changed_files: list[GitChangedFile] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status_token = parts[0].strip()
        status_prefix = status_token[:1].upper()
        if status_prefix in {"R", "C"} and len(parts) >= 3:
            previous_path = _normalize_git_path(parts[1])
            path = _normalize_git_path(parts[2])
            status = "renamed" if status_prefix == "R" else "copied"
        else:
            previous_path = None
            path = _normalize_git_path(parts[1])
            status = {
                "A": "added",
                "D": "deleted",
                "M": "modified",
                "T": "typechange",
                "U": "unknown",
            }.get(status_prefix, "unknown")
        changed_files.append(
            GitChangedFile(
                path=path,
                status=status,
                previous_path=previous_path,
            )
        )
    return changed_files


def _parse_numstat(stdout: str) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    for line in stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        additions = _to_int(parts[0])
        deletions = _to_int(parts[1])
        path = _normalize_git_path("\t".join(parts[2:]))
        result[path] = (additions, deletions)
    return result


def _match_changed_symbols(
    symbols: list[dict[str, Any]],
    changed_files: list[GitChangedFile],
) -> tuple[list[str], list[str]]:
    changed_paths = [item.path for item in changed_files]
    matched_ids: list[str] = []
    matched_qualnames: list[str] = []
    for symbol in symbols:
        file_path = symbol.get("file_path")
        if not isinstance(file_path, str) or not file_path:
            continue
        if not any(_path_matches(file_path, changed_path) for changed_path in changed_paths):
            continue
        symbol_id = symbol.get("symbol_id")
        if isinstance(symbol_id, str) and symbol_id not in matched_ids:
            matched_ids.append(symbol_id)
        qualname = symbol.get("qualname")
        if isinstance(qualname, str) and qualname not in matched_qualnames:
            matched_qualnames.append(qualname)
    return matched_ids, matched_qualnames


def _empty_summary(
    *,
    run_id: str,
    base_run_id: str | None,
    repo_root: str | None,
    base_sha: str | None,
    head_sha: str | None,
    reason: str,
) -> GitDiffSummary:
    return GitDiffSummary(
        run_id=run_id,
        base_run_id=base_run_id,
        repo_root=repo_root,
        base_sha=base_sha,
        head_sha=head_sha,
        computed=False,
        reason=reason,
    )


def _persist_if_requested(store: RunStore, run_id: str, summary: GitDiffSummary, persist: bool) -> GitDiffSummary:
    if persist:
        store.write_json(run_id, "normalized/git_diff.json", summary.model_dump())
    return summary


def _read_meta(store: RunStore, run_id: str) -> dict[str, Any]:
    meta = store.read_json(run_id, "meta.json")
    return meta if isinstance(meta, dict) else {}


def _resolve_repo_root(
    repo_root: str | Path | None,
    target_meta: dict[str, Any],
    base_meta: dict[str, Any],
) -> Path | None:
    for candidate in (
        repo_root,
        target_meta.get("repo_root"),
        base_meta.get("repo_root"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return Path(candidate)
        if isinstance(candidate, Path):
            return candidate
    return None


def _is_git_repo(repo_root: Path) -> bool:
    if shutil.which("git") is None:
        return False
    result = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0 and result.stdout.strip().lower() == "true"


def _run_git(repo_root: Path, *args: str) -> str:
    if shutil.which("git") is None:
        raise RuntimeError("git executable not found")
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "git command failed")
    return result.stdout


def _normalize_git_path(value: str) -> str:
    cleaned = value.strip().strip('"').replace("\\", "/")
    if " => " in cleaned:
        cleaned = cleaned.split(" => ", 1)[-1]
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _path_matches(left: str, right: str) -> bool:
    left_norm = _normalize_git_path(left)
    right_norm = _normalize_git_path(right)
    return (
        left_norm == right_norm
        or left_norm.endswith(f"/{right_norm}")
        or right_norm.endswith(f"/{left_norm}")
    )


def _first_string(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value
    return None


def _to_int(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


def _join_reason(*parts: str) -> str:
    cleaned = [part.strip() for part in parts if part and part.strip()]
    return "; ".join(cleaned)
