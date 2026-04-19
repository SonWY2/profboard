from __future__ import annotations

from backend.app.services.baselines import resolve_baseline_for_compare
from backend.app.storage.run_store import RunStore


def seed_meta(
    store: RunStore,
    run_id: str,
    *,
    created_at: str,
    scenario: str = "search_smoke",
    target: str = "uvicorn examples.fastapi_app.app.main:app",
    baseline_of: str | None = None,
) -> None:
    store.write_json(
        run_id,
        "meta.json",
        {
            "run_id": run_id,
            "label": run_id,
            "created_at": created_at,
            "scenario": scenario,
            "target": target,
            "git_sha": run_id,
            "baseline_of": baseline_of,
            "tools_used": ["mock_pyspy"],
        },
    )


def test_baseline_selection_prefers_explicit_base_run_id(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "explicit_base", created_at="2026-04-18T09:00:00")
    seed_meta(store, "meta_base", created_at="2026-04-18T09:30:00")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", baseline_of="meta_base")

    selection = resolve_baseline_for_compare(store, "target", base_run_id="explicit_base")

    assert selection.selected is True
    assert selection.base_run_id == "explicit_base"
    assert selection.baseline_selection == "explicit"
    assert selection.selected_by == "explicit"
    assert selection.source == "explicit_base_run_id"


def test_baseline_selection_prefers_target_meta_baseline_of(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "meta_base", created_at="2026-04-18T09:00:00")
    seed_meta(store, "same_scenario", created_at="2026-04-18T09:30:00")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", baseline_of="meta_base")

    selection = resolve_baseline_for_compare(store, "target")

    assert selection.selected is True
    assert selection.base_run_id == "meta_base"
    assert selection.baseline_selection == "auto"
    assert selection.selected_by == "target_baseline_of"
    assert selection.source == "target_meta.baseline_of"


def test_baseline_selection_prefers_latest_compatible_older_run(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "older_same", created_at="2026-04-18T09:00:00")
    seed_meta(store, "latest_same", created_at="2026-04-18T09:45:00")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00")

    selection = resolve_baseline_for_compare(store, "target")

    assert selection.selected is True
    assert selection.base_run_id == "latest_same"
    assert selection.baseline_selection == "auto"
    assert selection.selected_by == "scenario_target"
    assert selection.source == "same_scenario_compatible_target"


def test_baseline_selection_uses_default_baseline_env_before_latest_older_run(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "default_base", created_at="2026-04-18T08:30:00", scenario="other_scenario")
    seed_meta(store, "older_fallback", created_at="2026-04-18T09:30:00", scenario="other_scenario")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", scenario="search_smoke")
    monkeypatch.setenv("PROFBOARD_DEFAULT_BASELINE", "default_base")

    selection = resolve_baseline_for_compare(store, "target")

    assert selection.selected is True
    assert selection.base_run_id == "default_base"
    assert selection.baseline_selection == "auto"
    assert selection.selected_by == "default_baseline"
    assert selection.source == "default_baseline"


def test_baseline_selection_falls_back_to_latest_older_run(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "older_a", created_at="2026-04-18T09:00:00", scenario="first")
    seed_meta(store, "older_b", created_at="2026-04-18T09:45:00", scenario="second")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", scenario="search_smoke")
    monkeypatch.delenv("PROFBOARD_DEFAULT_BASELINE", raising=False)

    selection = resolve_baseline_for_compare(store, "target")

    assert selection.selected is True
    assert selection.base_run_id == "older_b"
    assert selection.baseline_selection == "auto"
    assert selection.selected_by == "latest_older"
    assert selection.source == "latest_older_run"


def test_baseline_selection_returns_none_when_no_baseline_available(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", baseline_of=None)
    monkeypatch.delenv("PROFBOARD_DEFAULT_BASELINE", raising=False)

    selection = resolve_baseline_for_compare(store, "target")

    assert selection.selected is False
    assert selection.base_run_id is None
    assert selection.baseline_selection == "unresolved"
    assert selection.selected_by == "none"
    assert selection.source == "none"


def test_baseline_selection_never_chooses_the_target_run_itself(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    seed_meta(store, "target", created_at="2026-04-18T10:00:00", baseline_of="target")
    monkeypatch.setenv("PROFBOARD_DEFAULT_BASELINE", "target")

    selection = resolve_baseline_for_compare(store, "target")
    explicit_selection = resolve_baseline_for_compare(store, "target", base_run_id="target")

    assert selection.selected is False
    assert selection.base_run_id is None
    assert selection.baseline_selection == "unresolved"
    assert selection.selected_by == "none"
    assert selection.source == "none"
    assert explicit_selection.selected is False
    assert explicit_selection.base_run_id is None
    assert explicit_selection.baseline_selection == "unresolved"
    assert explicit_selection.selected_by == "none"
    assert explicit_selection.source == "none"
