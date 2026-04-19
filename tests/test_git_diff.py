from __future__ import annotations

import subprocess
from pathlib import Path

from backend.app.services.git_diff import build_git_diff_summary
from backend.app.storage.run_store import RunStore


def _run_git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _init_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    _run_git(repo_root, "init")
    _run_git(repo_root, "config", "user.email", "test@example.com")
    _run_git(repo_root, "config", "user.name", "Test User")

    source = repo_root / "app"
    source.mkdir()
    module = source / "module.py"
    module.write_text("def value():\n    return 1\n", encoding="utf-8")
    _run_git(repo_root, "add", "app/module.py")
    _run_git(repo_root, "commit", "-m", "base")
    base_sha = _run_git(repo_root, "rev-parse", "HEAD")

    module.write_text("def value():\n    return 2\n\n\ndef extra():\n    return 3\n", encoding="utf-8")
    _run_git(repo_root, "add", "app/module.py")
    _run_git(repo_root, "commit", "-m", "head")
    head_sha = _run_git(repo_root, "rev-parse", "HEAD")
    return repo_root, base_sha, head_sha


def _seed_run(store: RunStore, run_id: str, *, repo_root: Path, git_sha: str, baseline_of: str | None = None) -> None:
    store.write_run(
        run_id,
        meta={
            "run_id": run_id,
            "label": run_id,
            "created_at": "2026-04-18T10:00:00",
            "scenario": "git_diff_demo",
            "target": "demo",
            "repo_root": str(repo_root),
            "git_sha": git_sha,
            "baseline_of": baseline_of,
            "tools_used": ["static_analyzer"],
        },
        summary={"cpu_total_pct": 1.0, "peak_alloc_mb": 2.0, "p95_ms": 3.0, "total_issues": 0},
        symbols=[
            {
                "symbol_id": "sym::value",
                "name": "value",
                "qualname": "app.module::value",
                "file_path": "app/module.py",
                "kind": "function",
                "start_line": 1,
                "end_line": 2,
                "tags": [],
            }
        ],
        edges=[],
        symbol_metrics=[
            {
                "symbol_id": "sym::value",
                "cpu_pct": 1.0,
                "wall_ms": 1.0,
                "alloc_mb": 0.0,
                "invocations": 1,
                "hot_score": 1.0,
            }
        ],
        line_metrics=[],
        profile_samples=[],
        issues=[],
    )


def test_build_git_diff_summary_computes_and_persists_changed_files(tmp_path):
    repo_root, base_sha, head_sha = _init_repo(tmp_path)
    store = RunStore(runs_dir=tmp_path / "runs")
    _seed_run(store, "base", repo_root=repo_root, git_sha=base_sha)
    _seed_run(store, "target", repo_root=repo_root, git_sha=head_sha, baseline_of="base")

    summary = build_git_diff_summary(store, "target")

    assert summary.computed is True
    assert summary.base_run_id == "base"
    assert summary.repo_root == str(repo_root.resolve())
    assert summary.changed_file_paths == ["app/module.py"]
    assert summary.changed_file_count == 1
    assert summary.changed_symbol_ids == ["sym::value"]
    assert summary.changed_symbol_count == 1
    assert summary.changed_files[0].path == "app/module.py"
    assert summary.changed_files[0].status == "modified"
    assert summary.changed_files[0].additions > 0
    assert summary.changed_files[0].deletions > 0

    persisted = store.read_json("target", "normalized/git_diff.json")
    assert persisted["computed"] is True
    assert persisted["changed_file_paths"] == ["app/module.py"]
