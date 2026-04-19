from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.routers import watch as watch_router
from backend.app.services.watch import WatchManager
from backend.app.schemas import WatchStartRequest
from backend.app.storage.run_store import RunStore


@pytest.fixture
def watch_store(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    manager = WatchManager(store=store)
    monkeypatch.setattr(watch_router, "store", store)
    monkeypatch.setattr(watch_router, "watch_manager", manager)
    return store, manager


@pytest.fixture
def watch_client(watch_store):
    store, _ = watch_store
    return TestClient(app), store


def _seed_project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    module = project / "app.py"
    module.write_text(
        "def answer():\n"
        "    return 1\n",
        encoding="utf-8",
    )
    return project, module


def _mutate_module(module):
    module.write_text(
        "def answer():\n"
        "    return 1\n\n"
        "def branch(flag):\n"
        "    if flag:\n"
        "        return 2\n"
        "    return 0\n",
        encoding="utf-8",
    )


def test_watch_manager_triggers_static_analysis_without_polluting_runs_list(watch_store, tmp_path):
    store, manager = watch_store
    project, module = _seed_project(tmp_path)

    started = manager.start(
        WatchStartRequest(
            paths=[str(project)],
            module_path=str(project),
            action="static",
            debounce_seconds=0,
            label="watch demo",
        )
    )
    watch_id = started["watch_id"]

    assert started["status"] == "active"
    assert store.list_run_ids() == []
    assert (store.runs_dir / ".sessions" / "watch" / f"{watch_id}.json").exists()

    _mutate_module(module)

    scanned = manager.scan(watch_id)
    assert scanned["scan_result"]["triggered"] is True
    assert scanned["scan_result"]["trigger_actions"] == ["static"]
    assert module.resolve().as_posix() in scanned["scan_result"]["changed_paths"]
    assert len(scanned["generated_run_ids"]) == 1

    run_id = scanned["generated_run_ids"][0]
    assert run_id.startswith(f"{watch_id}_static_")
    assert store.list_run_ids() == [run_id]
    assert store.read_json(run_id, "meta.json")["scenario"] == "static_analysis"

    stopped = manager.stop(watch_id)
    assert stopped["status"] == "stopped"

    with pytest.raises(ValueError):
        manager.scan(watch_id)


def test_watch_api_contract_start_scan_and_stop(watch_client, tmp_path):
    client, store = watch_client
    project, module = _seed_project(tmp_path)

    response = client.post(
        "/watch/start",
        json={
            "paths": [str(project)],
            "module_path": str(project),
            "action": "static",
            "debounce_seconds": 0,
            "label": "watch api",
        },
    )
    assert response.status_code == 200
    started = response.json()
    watch_id = started["watch_id"]
    assert started["status"] == "active"
    assert started["scan_result"] is None
    assert store.list_run_ids() == []

    _mutate_module(module)

    scan_response = client.post(f"/watch/{watch_id}/scan")
    assert scan_response.status_code == 200
    scanned = scan_response.json()
    assert scanned["scan_result"]["triggered"] is True
    assert scanned["scan_result"]["trigger_actions"] == ["static"]
    assert len(scanned["generated_run_ids"]) == 1

    get_response = client.get(f"/watch/{watch_id}")
    assert get_response.status_code == 200
    assert get_response.json()["status"] == "active"

    stop_response = client.post(f"/watch/{watch_id}/stop")
    assert stop_response.status_code == 200
    assert stop_response.json()["status"] == "stopped"

    scan_after_stop = client.post(f"/watch/{watch_id}/scan")
    assert scan_after_stop.status_code == 400
    assert scan_after_stop.json()["detail"] == "watch session is stopped"
