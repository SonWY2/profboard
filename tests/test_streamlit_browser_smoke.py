from __future__ import annotations

import os
import re
import subprocess
import sys
import time

import pytest
import requests
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import expect, sync_playwright

from tests.test_streamlit_e2e import APP_PATH, REPO_ROOT, _free_port, _seed_ui_runs, _start_backend


def _wait_for_http(url: str, timeout_seconds: int = 30) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            if requests.get(url, timeout=1).ok:
                return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"server did not start in time: {url}")


def _start_streamlit(backend_url: str) -> tuple[subprocess.Popen[str], str]:
    port = _free_port()
    env = os.environ.copy()
    env["PROFBOARD_STREAMLIT_BACKEND"] = backend_url
    env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(APP_PATH),
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--server.address",
            "127.0.0.1",
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    url = f"http://127.0.0.1:{port}"
    _wait_for_http(url)
    return proc, url


def _stop_process(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_streamlit_browser_smoke_renders_core_navigation_and_filters(tmp_path):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    _seed_ui_runs(runs_dir)

    backend_proc, backend_url = _start_backend(runs_dir)
    streamlit_proc: subprocess.Popen[str] | None = None

    try:
        streamlit_proc, streamlit_url = _start_streamlit(backend_url)
        with sync_playwright() as p:
            browser = None
            try:
                try:
                    browser = p.chromium.launch(headless=True)
                except PlaywrightError as exc:
                    pytest.skip(f"Chromium browser is unavailable for Playwright: {exc}")

                page = browser.new_page(viewport={"width": 1440, "height": 1600})
                page_errors: list[str] = []
                console_errors: list[str] = []
                page.on("pageerror", lambda exc: page_errors.append(str(exc)))
                page.on(
                    "console",
                    lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
                )

                page.goto(streamlit_url, wait_until="domcontentloaded")
                page.wait_for_timeout(6000)

                expect(page).to_have_title("ProfBoard MVP")
                expect(page.get_by_text("ProfBoard MVP")).to_be_visible(timeout=15000)
                expect(page.get_by_text("화면 지도")).to_be_visible(timeout=15000)
                tabs = page.locator('[role="tab"]')
                expect(tabs).to_have_count(6, timeout=15000)
                assert tabs.all_inner_texts() == [
                    "Overview",
                    "Code Map",
                    "Flame",
                    "Line & Memory",
                    "Compare",
                    "Live Test",
                ]
                assert page.locator('[role="tab"][aria-selected="true"]').inner_text() == "Overview"
                expect(page.get_by_role("combobox", name=re.compile("current run"))).to_have_attribute(
                    "aria-label", "Selected ui_target. current run", timeout=15000
                )
                expect(page.get_by_text("Run: ui_target")).to_be_visible(timeout=15000)
                expect(page.get_by_text("점수는 좋은 점수가 아닙니다.")).to_be_visible(timeout=15000)
                expect(page.get_by_text("용어 빠른 설명")).to_be_visible(timeout=15000)

                page.get_by_role("tab", name="Code Map").click()
                expect(page.get_by_text("코드 Flow Graph")).to_be_visible(timeout=15000)
                expect(page.get_by_text("API route focus")).to_be_visible(timeout=15000)
                api_focus = page.get_by_role("combobox", name=re.compile("API route focus"))
                api_focus.click()
                page.get_by_role("option", name="/v1/search").click()
                expect(page.get_by_text("선택한 API")).to_be_visible(timeout=15000)
                expect(page.get_by_text("Git diff: 1 files, 2 symbols")).to_be_visible(timeout=15000)

                page.get_by_role("tab", name="Compare").click()
                expect(page.get_by_text("3 symbol deltas, 4 issue deltas")).to_be_visible(timeout=15000)
                page.get_by_text("regression only", exact=True).click()
                expect(page.get_by_text("2 symbol deltas, 2 issue deltas")).to_be_visible(timeout=15000)
                expect(page.get_by_role("combobox", name=re.compile("base run"))).to_have_attribute(
                    "aria-label", "Selected ui_base. base run", timeout=15000
                )

                page.get_by_role("tab", name="Live Test").click()
                expect(page.get_by_text("실행 중인 서버에 같은 요청을 여러 번 보내고")).to_be_visible(timeout=15000)
                expect(page.get_by_role("button", name="Run live test")).to_be_visible(timeout=15000)

                page.get_by_role("tab", name="Line & Memory").click()
                expect(page.get_by_text("3 line metrics, 2 memory issues")).to_be_visible(timeout=15000)
                file_filter = page.get_by_role("combobox", name=re.compile("file filter"))
                file_filter.click()
                page.get_by_role("option", name="app/alpha.py").click()
                expect(file_filter).to_have_attribute(
                    "aria-label", "Selected app/alpha.py. file filter", timeout=15000
                )
                page.get_by_text("leak risk only", exact=True).click()
                expect(page.get_by_text("2 line metrics, 1 memory issues")).to_be_visible(timeout=15000)

                page.get_by_role("tab", name="Overview").click()
                expect(page.get_by_role("button", name="Export markdown")).to_be_visible(timeout=15000)

                assert page_errors == []
                assert console_errors == []
            finally:
                if browser is not None:
                    browser.close()
    finally:
        _stop_process(streamlit_proc)
        _stop_process(backend_proc)
