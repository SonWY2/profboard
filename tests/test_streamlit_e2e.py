from __future__ import annotations

import contextlib
import io
import os
import socket
import subprocess
import time
from pathlib import Path

import requests
from streamlit.testing.v1 import AppTest

from backend.app.storage.run_store import RunStore


REPO_ROOT = Path(__file__).resolve().parents[1]
APP_PATH = REPO_ROOT / "frontend" / "streamlit_app.py"


@contextlib.contextmanager
def _silence_output():
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        yield


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run_git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _seed_ui_runs(runs_dir: Path) -> None:
    repo_root = runs_dir.parent / "repo"
    repo_root.mkdir()
    _run_git(repo_root, "init")
    _run_git(repo_root, "config", "user.email", "ui@example.com")
    _run_git(repo_root, "config", "user.name", "UI Test")

    app_dir = repo_root / "app"
    app_dir.mkdir()
    services_file = app_dir / "services.py"
    services_file.write_text("def hot_path():\n    return 1\n\n\ndef cold_path():\n    return 2\n", encoding="utf-8")
    _run_git(repo_root, "add", "app/services.py")
    _run_git(repo_root, "commit", "-m", "base")
    base_sha = _run_git(repo_root, "rev-parse", "HEAD")

    services_file.write_text(
        "def hot_path():\n    return 3\n\n\ndef cold_path():\n    return 2\n\n\ndef helper():\n    return 4\n",
        encoding="utf-8",
    )
    _run_git(repo_root, "add", "app/services.py")
    _run_git(repo_root, "commit", "-m", "head")
    head_sha = _run_git(repo_root, "rev-parse", "HEAD")

    store = RunStore(runs_dir=runs_dir)
    common_meta = {
        "scenario": "search_smoke",
        "target": "uvicorn app.main:app",
        "repo_root": str(repo_root),
        "tools_used": ["mock_pyspy"],
    }

    symbols = [
        {
            "symbol_id": "sym::route",
            "name": "search_endpoint",
            "qualname": "app.routes::search_endpoint",
            "file_path": "app/routes.py",
            "kind": "route",
            "start_line": 1,
            "end_line": 10,
            "tags": [],
        },
        {
            "symbol_id": "sym::hot",
            "name": "hot_path",
            "qualname": "app.services::hot_path",
            "file_path": "app/services.py",
            "kind": "function",
            "start_line": 1,
            "end_line": 4,
            "tags": [],
        },
        {
            "symbol_id": "sym::cold",
            "name": "cold_path",
            "qualname": "app.services::cold_path",
            "file_path": "app/services.py",
            "kind": "function",
            "start_line": 6,
            "end_line": 8,
            "tags": [],
        },
    ]
    edges = [{"src_symbol_id": "sym::route", "dst_symbol_id": "sym::hot", "edge_kind": "route_to_handler"}]
    profile_samples = [
        {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint", "hot_path"], "value": 10, "unit": "samples", "route": "/v1/search"},
        {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint", "hot_path"], "value": 100, "unit": "ms", "route": "/v1/search"},
        {"profile_kind": "alloc", "stack": ["request:/v1/search", "search_endpoint", "hot_path"], "value": 4, "unit": "mb", "route": "/v1/search"},
    ]
    route_metrics_base = [
        {
            "route": "/v1/search",
            "method": "GET",
            "request_count": 5,
            "p50_ms": 90.0,
            "p95_ms": 120.0,
            "p99_ms": 120.0,
            "max_ms": 120.0,
            "cpu_pct": 70.0,
            "wall_ms": 120.0,
            "alloc_mb": 16.0,
            "sample_count": 5,
            "error_count": 0,
            "issue_count": 1,
            "hot_score": 42.0,
            "source_profiler": "mock_pyspy",
            "scenario": "search_smoke",
        }
    ]
    route_metrics_target = [
        {
            "route": "/v1/search",
            "method": "GET",
            "request_count": 5,
            "p50_ms": 110.0,
            "p95_ms": 150.0,
            "p99_ms": 150.0,
            "max_ms": 150.0,
            "cpu_pct": 85.0,
            "wall_ms": 150.0,
            "alloc_mb": 20.0,
            "sample_count": 5,
            "error_count": 0,
            "issue_count": 1,
            "hot_score": 52.0,
            "source_profiler": "mock_pyspy",
            "scenario": "search_smoke",
        }
    ]
    base_issues = [
        {
            "run_id": "ui_base",
            "issue_kind": "request_regression",
            "target_type": "route",
            "target_ref": "/v1/search",
            "score": 20.0,
            "severity": "medium",
            "summary": "route slower",
            "evidence": {"route": "/v1/search"},
        },
        {
            "run_id": "ui_base",
            "issue_kind": "cpu_hotspot",
            "target_type": "function",
            "target_ref": "app/services.py::hot_path",
            "score": 30.0,
            "severity": "high",
            "summary": "hot path",
            "evidence": {"file_path": "app/services.py"},
        },
        {
            "run_id": "ui_base",
            "issue_kind": "alloc_spike",
            "target_type": "file",
            "target_ref": "app/alpha.py",
            "score": 15.0,
            "severity": "medium",
            "summary": "alpha alloc",
            "evidence": {"file_path": "app/alpha.py"},
        },
        {
            "run_id": "ui_base",
            "issue_kind": "leak_risk",
            "target_type": "line",
            "target_ref": "app/alpha.py:10",
            "score": 5.0,
            "severity": "low",
            "summary": "alpha leak",
            "evidence": {"file_path": "app/alpha.py"},
        },
    ]
    target_issues = [
        {
            "run_id": "ui_target",
            "issue_kind": "request_regression",
            "target_type": "route",
            "target_ref": "/v1/search",
            "score": 40.0,
            "severity": "high",
            "summary": "route slower",
            "evidence": {"route": "/v1/search"},
        },
        {
            "run_id": "ui_target",
            "issue_kind": "cpu_hotspot",
            "target_type": "function",
            "target_ref": "app/services.py::hot_path",
            "score": 10.0,
            "severity": "medium",
            "summary": "hot path",
            "evidence": {"file_path": "app/services.py"},
        },
        {
            "run_id": "ui_target",
            "issue_kind": "alloc_spike",
            "target_type": "file",
            "target_ref": "app/alpha.py",
            "score": 20.0,
            "severity": "medium",
            "summary": "alpha alloc",
            "evidence": {"file_path": "app/alpha.py"},
        },
        {
            "run_id": "ui_target",
            "issue_kind": "leak_risk",
            "target_type": "line",
            "target_ref": "app/alpha.py:10",
            "score": 2.0,
            "severity": "low",
            "summary": "alpha leak",
            "evidence": {"file_path": "app/alpha.py"},
        },
    ]

    store.write_run(
        "ui_base",
        meta={
            "run_id": "ui_base",
            "label": "UI Base",
            "created_at": "2026-04-18T09:00:00",
            "baseline_of": None,
            "git_sha": base_sha,
            **common_meta,
        },
        summary={"cpu_total_pct": 70.0, "peak_alloc_mb": 80.0, "p95_ms": 120.0, "total_issues": 4},
        symbols=symbols,
        edges=edges,
        symbol_metrics=[
            {"symbol_id": "sym::route", "cpu_pct": 10.0, "wall_ms": 10.0, "alloc_mb": 2.0, "invocations": 100, "hot_score": 10.0},
            {"symbol_id": "sym::hot", "cpu_pct": 25.0, "wall_ms": 25.0, "alloc_mb": 3.0, "invocations": 80, "hot_score": 25.0},
            {"symbol_id": "sym::cold", "cpu_pct": 5.0, "wall_ms": 5.0, "alloc_mb": 1.0, "invocations": 20, "hot_score": 5.0},
        ],
        line_metrics=[
            {"file_path": "app/alpha.py", "line_no": 10, "cpu_pct": 2.0, "wall_ms": 4.0, "alloc_mb": 8.0, "leak_score": 0.0},
            {"file_path": "app/alpha.py", "line_no": 11, "cpu_pct": 3.0, "wall_ms": 6.0, "alloc_mb": 12.0, "leak_score": 0.9},
            {"file_path": "app/beta.py", "line_no": 20, "cpu_pct": 1.0, "wall_ms": 2.0, "alloc_mb": 3.0, "leak_score": 0.0},
        ],
        route_metrics=route_metrics_base,
        profile_samples=profile_samples,
        issues=base_issues,
    )
    store.write_run(
        "ui_target",
        meta={
            "run_id": "ui_target",
            "label": "UI Target",
            "created_at": "2026-04-18T10:00:00",
            "baseline_of": "ui_base",
            "git_sha": head_sha,
            "git_base_sha": base_sha,
            "git_head_sha": head_sha,
            **common_meta,
        },
        summary={"cpu_total_pct": 85.0, "peak_alloc_mb": 100.0, "p95_ms": 150.0, "total_issues": 4},
        symbols=symbols,
        edges=edges,
        symbol_metrics=[
            {"symbol_id": "sym::route", "cpu_pct": 20.0, "wall_ms": 20.0, "alloc_mb": 4.0, "invocations": 120, "hot_score": 20.0},
            {"symbol_id": "sym::hot", "cpu_pct": 5.0, "wall_ms": 5.0, "alloc_mb": 1.0, "invocations": 40, "hot_score": 5.0},
            {"symbol_id": "sym::cold", "cpu_pct": 30.0, "wall_ms": 30.0, "alloc_mb": 2.0, "invocations": 30, "hot_score": 30.0},
        ],
        line_metrics=[
            {"file_path": "app/alpha.py", "line_no": 10, "cpu_pct": 4.0, "wall_ms": 8.0, "alloc_mb": 10.0, "leak_score": 0.2},
            {"file_path": "app/alpha.py", "line_no": 11, "cpu_pct": 6.0, "wall_ms": 10.0, "alloc_mb": 18.0, "leak_score": 1.4},
            {"file_path": "app/beta.py", "line_no": 20, "cpu_pct": 2.0, "wall_ms": 3.0, "alloc_mb": 5.0, "leak_score": 0.0},
        ],
        route_metrics=route_metrics_target,
        profile_samples=[
            {"profile_kind": "cpu", "stack": ["request:/v1/search", "search_endpoint", "hot_path"], "value": 20, "unit": "samples", "route": "/v1/search"},
            {"profile_kind": "wall", "stack": ["request:/v1/search", "search_endpoint", "cold_path"], "value": 140, "unit": "ms", "route": "/v1/search"},
            {"profile_kind": "alloc", "stack": ["request:/v1/search", "search_endpoint", "cold_path"], "value": 8, "unit": "mb", "route": "/v1/search"},
        ],
        issues=target_issues,
    )


def _wait_for_backend(port: int) -> None:
    deadline = time.time() + 30
    url = f"http://127.0.0.1:{port}/health"
    while time.time() < deadline:
        try:
            if requests.get(url, timeout=1).ok:
                return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("backend did not start in time")


def _start_backend(runs_dir: Path) -> tuple[subprocess.Popen[str], str]:
    port = _free_port()
    env = os.environ.copy()
    env["PROFBOARD_RUNS_DIR"] = str(runs_dir)
    proc = subprocess.Popen(
        [str(REPO_ROOT / ".venv/bin/python"), "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    _wait_for_backend(port)
    return proc, f"http://127.0.0.1:{port}"


def _widget_by_label(widgets, label: str):
    for widget in widgets:
        if widget.label == label:
            return widget
    raise AssertionError(f"widget not found: {label}")


def test_streamlit_e2e_renders_core_tabs_and_reacts_to_filters(tmp_path, monkeypatch):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    _seed_ui_runs(runs_dir)
    proc, backend_url = _start_backend(runs_dir)
    monkeypatch.setenv("PROFBOARD_STREAMLIT_BACKEND", backend_url)

    try:
        with _silence_output():
            at = AppTest.from_file(str(APP_PATH))
            at.run(timeout=30)

        assert [tab.label for tab in at.tabs] == ["Overview", "Code Map", "Flame", "Line & Memory", "Compare", "Live Test"]
        assert at.title[0].value == "ProfBoard MVP"
        assert _widget_by_label(at.radio, "mode").value == "API"
        assert _widget_by_label(at.selectbox, "current run").value == "ui_target"
        assert _widget_by_label(at.selectbox, "base run").value == "ui_base"
        assert _widget_by_label(at.tabs[1].selectbox, "API route focus").value == "All APIs"
        assert _widget_by_label(at.tabs[5].text_input, "live base URL").value == "http://127.0.0.1:8000"
        assert any("점수는 좋은 점수가 아닙니다." in markdown.value for markdown in at.markdown)
        assert any(exp.label == "용어 빠른 설명" for exp in at.expander)
        assert at.tabs[1].caption[0].value.startswith("Git diff: 1 files, ")
        assert at.tabs[1].caption[0].value.endswith(" symbols")
        assert at.tabs[4].caption[0].value == "3 symbol deltas, 4 issue deltas"
        assert at.tabs[3].caption[0].value == "3 line metrics, 2 memory issues"

        with _silence_output():
            _widget_by_label(at.tabs[4].checkbox, "regression only").check()
            at.run(timeout=30)
        assert at.tabs[4].caption[0].value == "2 symbol deltas, 2 issue deltas"

        with _silence_output():
            _widget_by_label(at.tabs[3].selectbox, "file filter").set_value("app/alpha.py")
            _widget_by_label(at.tabs[3].checkbox, "leak risk only").check()
            at.run(timeout=30)
        assert at.tabs[3].caption[0].value == "2 line metrics, 1 memory issues"

        with _silence_output():
            _widget_by_label(at.tabs[5].text_input, "live base URL").set_value(backend_url)
            _widget_by_label(at.tabs[5].text_area, "live request paths").set_value("/health")
            _widget_by_label(at.tabs[5].number_input, "live repeat").set_value(2)
            _widget_by_label(at.tabs[5].text_input, "live run id").set_value("live_ui_probe")
            _widget_by_label(at.tabs[5].button, "Run live test").click()
            at.run(timeout=30)

        assert _widget_by_label(at.selectbox, "current run").value == "live_ui_probe"
        assert any(subheader.value == "Run: live_ui_probe" for subheader in at.subheader)

        with _silence_output():
            _widget_by_label(at.button, "Export markdown").click()
            at.run(timeout=30)

        assert any(exp.label == "Markdown preview" for exp in at.expander)
        assert at.code[0].value.startswith("# ProfBoard Report: live_ui_probe")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
