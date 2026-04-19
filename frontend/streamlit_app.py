from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

from backend.app.services.view_filters import (
    collect_line_memory_files,
    filter_compare_issue_deltas,
    filter_compare_symbol_deltas,
    filter_line_metrics,
    filter_memory_issues,
)
from backend.app.services.issue_annotations import delete_issue_annotation, list_annotated_issues, update_issue_annotation
from backend.app.services.markdown_export import export_markdown_report
from backend.app.storage.run_store import RunStore

BASE_DIR = Path(__file__).resolve().parents[1]
RUNS_DIR = BASE_DIR / "runs"
DEFAULT_BACKEND = os.getenv("PROFBOARD_STREAMLIT_BACKEND", "http://127.0.0.1:8010")
LOCAL_STORE = RunStore(runs_dir=RUNS_DIR)


st.set_page_config(page_title="ProfBoard MVP", page_icon=":material/query_stats:", layout="wide")


TERM_HELP = {
    "cpu": "CPU는 계산 작업이 얼마나 많이 쓰였는지 보는 값입니다. 높으면 코드가 많은 계산을 하고 있을 가능성이 큽니다.",
    "alloc": "메모리 할당량입니다. 높으면 객체를 많이 만들거나 큰 데이터를 계속 만들고 있을 가능성이 큽니다.",
    "p95": "전체 요청 중 느린 편에 속하는 95번째 백분위 응답 시간입니다. 평균보다 사용자가 느끼는 지연을 더 잘 보여줍니다.",
    "issue": "ProfBoard가 문제 가능성이 높다고 판단한 항목입니다. 좋은 점수가 아니라, 높을수록 먼저 확인해야 한다는 뜻입니다.",
    "score": "issue의 위험/우선순위 점수입니다. 높을수록 좋은 것이 아니라 나쁜 신호에 가깝고, 먼저 확인해야 합니다.",
    "severity": "영향도를 거칠게 나눈 등급입니다. high는 먼저 확인하고, medium은 증상과 함께 확인하세요.",
    "hot_score": "코드 의심도 점수입니다. CPU, 시간, 메모리 신호를 합쳐 계산하며, 높을수록 병목 후보로 먼저 확인해야 합니다.",
    "symbol": "함수, 클래스, 라우트처럼 코드에서 이름이 붙은 분석 단위입니다.",
    "route": "웹 요청 경로입니다. 예: /v1/search. route 문제가 있으면 사용자가 직접 느낄 가능성이 큽니다.",
    "flame": "호출 흐름을 면적으로 보여주는 그림입니다. 큰 면적일수록 해당 코드가 더 많은 시간을 썼다는 뜻입니다.",
    "line_metric": "파일의 특정 줄에서 관측된 CPU, 시간, 메모리 신호입니다.",
    "leak": "메모리가 해제되지 않고 남을 가능성을 나타내는 신호입니다. 실제 누수인지 코드를 확인해야 합니다.",
    "baseline": "비교 기준이 되는 이전 실행 결과입니다. 현재 run이 더 나빠졌는지 판단할 때 씁니다.",
    "delta": "기준 run과 현재 run의 차이입니다. 양수면 대체로 증가했고, 성능 값에서는 나빠졌을 가능성이 큽니다.",
    "regression": "이전 기준보다 성능이나 문제 점수가 나빠진 항목입니다.",
    "git_diff": "기준 커밋과 현재 커밋 사이에서 바뀐 파일과 코드입니다. 최근 바뀐 곳과 병목이 겹치면 먼저 확인하세요.",
    "live_test": "실행 중인 서버에 반복 요청을 보내 새 run을 만들고, route별 응답 시간과 실패를 동적으로 확인합니다.",
}


FRIENDLY_ISSUE_KIND = {
    "request_regression": "요청이 느려짐",
    "cpu_hotspot": "CPU 사용 집중",
    "alloc_spike": "메모리 할당 증가",
    "leak_risk": "메모리 누수 의심",
}


SEVERITY_WEIGHT = {"critical": 4, "high": 3, "medium": 2, "low": 1}
HTTP_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


@st.cache_data(ttl=10)
def api_get(url: str) -> Any:
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    return resp.json()


def api_request(method: str, url: str, json_body: dict[str, Any] | None = None) -> Any:
    resp = requests.request(method, url, json=json_body, timeout=20)
    resp.raise_for_status()
    if not resp.text:
        return None
    return resp.json()


def render_dashboard_css() -> None:
    st.markdown(
        """
        <style>
        .pb-section-title {
            font-size: 1.02rem;
            font-weight: 700;
            margin: 0.65rem 0 0.35rem;
            color: #111827;
        }
        .pb-hero {
            border: 1px solid #d8dee4;
            border-radius: 18px;
            padding: 1.1rem 1.25rem;
            margin: 0.15rem 0 0.9rem;
            background:
                radial-gradient(circle at 8% 20%, rgba(15, 118, 110, 0.12), transparent 28%),
                linear-gradient(135deg, #ffffff 0%, #f7faf9 48%, #eef6f3 100%);
            box-shadow: 0 8px 30px rgba(15, 23, 42, 0.06);
        }
        .pb-hero-title {
            font-size: 1.55rem;
            font-weight: 800;
            letter-spacing: -0.035em;
            color: #0f172a;
            margin-bottom: 0.2rem;
        }
        .pb-hero-subtitle {
            color: #475569;
            max-width: 58rem;
            line-height: 1.55;
        }
        .pb-chip-row {
            display: flex;
            flex-wrap: wrap;
            gap: 0.45rem;
            margin-top: 0.8rem;
        }
        .pb-chip {
            display: inline-flex;
            align-items: center;
            gap: 0.25rem;
            border: 1px solid #cbd5e1;
            border-radius: 999px;
            padding: 0.22rem 0.55rem;
            background: rgba(255, 255, 255, 0.78);
            color: #334155;
            font-size: 0.82rem;
            font-weight: 650;
        }
        .pb-help {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 1.05rem;
            height: 1.05rem;
            margin-left: 0.25rem;
            border: 1px solid #6b7280;
            border-radius: 50%;
            color: #111827;
            background: #ffffff;
            font-size: 0.72rem;
            font-weight: 700;
            cursor: help;
            vertical-align: text-top;
        }
        .pb-read-next {
            border: 1px solid #d8dee4;
            border-left: 5px solid #0f766e;
            border-radius: 12px;
            padding: 0.6rem 0.85rem;
            background: #f8fafc;
            margin: 0.3rem 0 0.8rem;
        }
        .pb-problem-row {
            border: 1px solid #d1d5db;
            border-radius: 8px;
            padding: 0.6rem 0.75rem;
            margin-bottom: 0.55rem;
            background: #ffffff;
        }
        .pb-problem-title {
            font-weight: 700;
            color: #111827;
        }
        .pb-muted {
            color: #4b5563;
            font-size: 0.9rem;
        }
        .pb-screen-guide {
            margin: 0.15rem 0 0.2rem;
        }
        .pb-screen-card {
            min-height: 4.0rem;
            border: 1px solid #d1d5db;
            border-radius: 10px;
            padding: 0.55rem 0.65rem;
            margin-bottom: 0.45rem;
            background: linear-gradient(145deg, #ffffff 0%, #f8fafc 100%);
        }
        .pb-screen-card b {
            display: block;
            color: #0f172a;
            margin-bottom: 0.12rem;
            font-size: 0.88rem;
        }
        .pb-screen-card span {
            display: block;
            color: #0f766e;
            font-weight: 700;
            margin-bottom: 0.12rem;
            font-size: 0.88rem;
        }
        .pb-score-legend {
            border: 1px solid #f59e0b;
            border-left: 5px solid #f59e0b;
            border-radius: 13px;
            padding: 0.65rem 0.85rem;
            margin: 0.35rem 0 0.7rem;
            background: #fffbeb;
            color: #1f2937;
            box-shadow: 0 4px 18px rgba(146, 64, 14, 0.05);
        }
        .pb-score-legend b {
            color: #92400e;
        }
        .pb-action-card {
            border: 1px solid #d8dee4;
            border-radius: 15px;
            padding: 0.82rem 0.95rem;
            background: linear-gradient(180deg, #ffffff 0%, #fbfcfc 100%);
            min-height: 6.25rem;
            box-shadow: 0 8px 24px rgba(15, 23, 42, 0.045);
        }
        .pb-action-card strong {
            color: #111827;
            display: block;
            margin-bottom: 0.25rem;
        }
        .pb-table-caption {
            color: #64748b;
            font-size: 0.86rem;
            margin: -0.15rem 0 0.45rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def help_badge(term_key: str) -> str:
    return f'<span class="pb-help" title="{escape(TERM_HELP[term_key])}">?</span>'


def section_heading(label: str, term_key: str | None = None) -> None:
    suffix = f" {help_badge(term_key)}" if term_key else ""
    st.markdown(f'<div class="pb-section-title">{escape(label)}{suffix}</div>', unsafe_allow_html=True)


def render_app_hero() -> None:
    st.markdown(
        """
        <div class="pb-hero">
            <div class="pb-hero-title">성능 이슈 탐색 보드</div>
            <div class="pb-hero-subtitle">
                성능 문제가 어디서 시작됐는지 초보자도 빠르게 판단할 수 있게, 결론 → 근거 → 상세 순서로 보여주는 로컬 프로파일링 대시보드입니다.
            </div>
            <div class="pb-chip-row">
                <span class="pb-chip">높은 점수 = 먼저 확인</span>
                <span class="pb-chip">API flow graph</span>
                <span class="pb-chip">live test</span>
                <span class="pb-chip">baseline compare</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def friendly_issue_kind(issue_kind: Any) -> str:
    issue_kind_text = str(issue_kind or "")
    return FRIENDLY_ISSUE_KIND.get(issue_kind_text, issue_kind_text.replace("_", " "))


def severity_rank(value: Any) -> int:
    return SEVERITY_WEIGHT.get(str(value or "").lower(), 0)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def prepare_priority_issues(issues: pd.DataFrame) -> pd.DataFrame:
    if issues.empty:
        return issues
    ranked = issues.copy()
    ranked["severity_rank"] = ranked["severity"].apply(severity_rank) if "severity" in ranked.columns else 0
    ranked["score_num"] = ranked["score"].apply(_safe_float) if "score" in ranked.columns else 0.0
    ranked["easy_issue"] = ranked["issue_kind"].apply(friendly_issue_kind) if "issue_kind" in ranked.columns else ""
    ranked["score_reading"] = ranked["score_num"].apply(score_reading)
    ranked["why_check"] = ranked.apply(_why_check_issue, axis=1)
    return ranked.sort_values(["pinned", "severity_rank", "score_num"], ascending=[False, False, False])


def _why_check_issue(row: pd.Series) -> str:
    issue_kind = str(row.get("issue_kind", ""))
    target_ref = str(row.get("target_ref", ""))
    if issue_kind == "request_regression":
        return f"사용자가 느끼는 요청 경로({target_ref})가 느려졌을 수 있습니다."
    if issue_kind == "cpu_hotspot":
        return "계산이 몰린 코드라 응답 지연의 원인일 수 있습니다."
    if issue_kind == "alloc_spike":
        return "객체나 데이터를 많이 만들어 메모리 사용량을 키울 수 있습니다."
    if issue_kind == "leak_risk":
        return "반복 실행 시 메모리가 계속 남는지 확인해야 합니다."
    return "점수와 위치를 기준으로 먼저 확인할 후보입니다."


def score_reading(value: Any) -> str:
    score = _safe_float(value)
    if score >= 80:
        return "매우 위험 - 바로 확인"
    if score >= 60:
        return "높음 - 우선 확인"
    if score >= 30:
        return "보통 - 증상 있으면 확인"
    return "낮음 - 후순위"


def hot_score_reading(value: Any) -> str:
    score = _safe_float(value)
    if score >= 80:
        return "강한 병목 후보"
    if score >= 60:
        return "병목 후보"
    if score >= 30:
        return "관찰 후보"
    return "낮은 의심도"


def hot_color(value: Any) -> str:
    score = _safe_float(value)
    if score >= 80:
        return "#ef4444"
    if score >= 60:
        return "#f97316"
    if score >= 30:
        return "#facc15"
    return "#bae6fd"


def render_score_legend() -> None:
    st.markdown(
        """
        <div class="pb-score-legend">
          <b>점수는 좋은 점수가 아닙니다.</b>
          <code>score</code>는 issue 위험도, <code>hot_score</code>는 코드 병목 의심도입니다.
          둘 다 높을수록 “나쁨/먼저 확인”입니다. 80 이상은 바로 보고, 60 이상은 우선 확인하세요.
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_term_guide() -> None:
    with st.expander("용어 빠른 설명", expanded=False):
        st.markdown(
            """
            - **CPU**: 계산 작업이 많이 쓰인 정도입니다.
            - **P95**: 느린 편의 요청 시간을 대표하는 값입니다. 평균보다 체감 지연을 찾기 좋습니다.
            - **Peak alloc**: 실행 중 가장 높았던 메모리 할당량입니다.
            - **Score**: issue 위험도입니다. 높을수록 좋은 것이 아니라 먼저 확인해야 합니다.
            - **Hot score**: 코드 병목 의심도입니다. 높을수록 해당 코드가 원인일 가능성이 큽니다.
            - **Regression**: 기준 run보다 나빠진 항목입니다.
            - **Delta**: 기준 run과 현재 run의 차이입니다.
            """,
        )


def render_reading_order() -> None:
    st.markdown(
        """
        <div class="pb-read-next">
          <b>읽는 순서:</b>
          결론 카드 → score/hot_score 높은 항목 → route/코드 상세 근거 → 필요하면 원본 상세
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_screen_guide() -> None:
    with st.expander("화면 지도", expanded=False, icon=":material/map:"):
        st.caption("궁금한 질문에 맞는 탭만 먼저 보세요.")
        cards = [
            ("급한 문제", "Overview", "결론"),
            ("의심 코드", "Code Map", "구조"),
            ("느린 호출", "Flame", "흐름"),
            ("라인/메모리", "Line & Memory", "파일"),
            ("나빠졌나", "Compare", "비교"),
            ("직접 돌리기", "Live Test", "새 run"),
        ]
        st.markdown('<div class="pb-screen-guide">', unsafe_allow_html=True)
        cols = st.columns(3)
        for index, (question, screen, detail) in enumerate(cards):
            with cols[index % 3]:
                st.markdown(
                    f"""
                    <div class="pb-screen-card">
                        <b>{escape(question)}</b>
                        <span>{escape(screen)}</span>
                        <div class="pb-muted">{escape(detail)}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        st.markdown("</div>", unsafe_allow_html=True)


def local_read(run_id: str, relative_path: str) -> Any:
    with (RUNS_DIR / run_id / relative_path).open("r", encoding="utf-8") as f:
        return json.load(f)


def local_read_optional(run_id: str, relative_path: str) -> Any | None:
    path = RUNS_DIR / run_id / relative_path
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def list_runs(mode: str, backend_url: str) -> list[dict[str, Any]]:
    if mode == "API":
        return api_get(f"{backend_url}/runs")
    runs = []
    for p in RUNS_DIR.iterdir():
        if p.is_dir() and (p / "meta.json").exists():
            runs.append(local_read(p.name, "meta.json"))
    runs.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return runs


def load_run_bundle(mode: str, backend_url: str, run_id: str) -> dict[str, Any]:
    if mode == "API":
        code_map = api_get(f"{backend_url}/runs/{run_id}/code-map")
        git_diff = code_map.get("git_diff")
        if git_diff is None:
            try:
                git_diff = api_get(f"{backend_url}/runs/{run_id}/git-diff")
            except Exception:
                git_diff = None
        code_map["git_diff"] = git_diff
        return {
            "meta": api_get(f"{backend_url}/runs/{run_id}")["meta"],
            "summary": api_get(f"{backend_url}/runs/{run_id}/summary"),
            "issues": api_get(f"{backend_url}/runs/{run_id}/issues?include_annotations=true"),
            "code_map": code_map,
            "flame_cpu": api_get(f"{backend_url}/runs/{run_id}/flame?profile_kind=cpu"),
            "flame_wall": api_get(f"{backend_url}/runs/{run_id}/flame?profile_kind=wall"),
            "flame_alloc": api_get(f"{backend_url}/runs/{run_id}/flame?profile_kind=alloc"),
            "line_metrics": api_get(f"{backend_url}/runs/{run_id}/line-metrics"),
            "route_metrics": api_get(f"{backend_url}/runs/{run_id}/route-metrics"),
        }
    code_map = {
        "symbols": local_read_optional(run_id, "normalized/symbols.json") or [],
        "edges": local_read_optional(run_id, "normalized/edges.json") or [],
        "symbol_metrics": local_read_optional(run_id, "normalized/symbol_metrics.json") or [],
        "git_diff": local_read_optional(run_id, "normalized/git_diff.json"),
    }
    profile_samples = local_read_optional(run_id, "normalized/profile_samples.json") or []
    return {
        "meta": local_read(run_id, "meta.json"),
        "summary": local_read_optional(run_id, "normalized/summary.json") or {},
        "issues": list_annotated_issues(LOCAL_STORE, run_id),
        "code_map": code_map,
        "flame_cpu": {"profile_kind": "cpu", "samples": profile_samples},
        "flame_wall": {
            "profile_kind": "wall",
            "samples": [x for x in profile_samples if x.get("profile_kind") == "wall"],
        },
        "flame_alloc": {
            "profile_kind": "alloc",
            "samples": [x for x in profile_samples if x.get("profile_kind") == "alloc"],
        },
        "line_metrics": local_read_optional(run_id, "normalized/line_metrics.json") or [],
        "route_metrics": local_read_optional(run_id, "normalized/route_metrics.json") or [],
    }


def compare_bundle(mode: str, backend_url: str, base_run_id: str, target_run_id: str) -> dict[str, Any]:
    if mode == "API":
        return api_get(f"{backend_url}/compare?base_run_id={base_run_id}&target_run_id={target_run_id}")
    from backend.app.services.compare import compare_runs
    return {
        "base_run_id": base_run_id,
        "target_run_id": target_run_id,
        **compare_runs(
            base_summary=local_read(base_run_id, "normalized/summary.json"),
            target_summary=local_read(target_run_id, "normalized/summary.json"),
            base_symbol_metrics=local_read(base_run_id, "normalized/symbol_metrics.json"),
            target_symbol_metrics=local_read(target_run_id, "normalized/symbol_metrics.json"),
            base_issues=local_read(base_run_id, "normalized/issues.json"),
            target_issues=local_read(target_run_id, "normalized/issues.json"),
            symbols=local_read(target_run_id, "normalized/symbols.json"),
        ),
    }


def load_issues_bundle(mode: str, backend_url: str, run_id: str) -> list[dict[str, Any]]:
    if mode == "API":
        return api_get(f"{backend_url}/runs/{run_id}/issues?include_annotations=true")
    return list_annotated_issues(LOCAL_STORE, run_id)


def save_issue_annotation(
    mode: str,
    backend_url: str,
    run_id: str,
    issue_key: str,
    *,
    note: str,
    status: str,
    labels: list[str],
    pinned: bool,
) -> dict[str, Any]:
    payload = {"note": note, "status": status, "labels": labels, "pinned": pinned}
    if mode == "API":
        return api_request("PUT", f"{backend_url}/runs/{run_id}/issues/{issue_key}/annotation", payload)
    return update_issue_annotation(
        LOCAL_STORE,
        run_id,
        issue_key,
        note=note,
        status=status,
        labels=labels,
        pinned=pinned,
    )


def delete_issue_annotation_action(mode: str, backend_url: str, run_id: str, issue_key: str) -> Any:
    if mode == "API":
        return api_request("DELETE", f"{backend_url}/runs/{run_id}/issues/{issue_key}/annotation")
    return delete_issue_annotation(LOCAL_STORE, run_id, issue_key)


def export_markdown_action(
    mode: str,
    backend_url: str,
    run_id: str,
    *,
    base_run_id: str | None = None,
    include_annotations: bool = True,
    include_unpinned_issues: bool = True,
    max_issues: int = 10,
) -> dict[str, Any]:
    payload = {
        "base_run_id": base_run_id,
        "include_annotations": include_annotations,
        "include_unpinned_issues": include_unpinned_issues,
        "max_issues": max_issues,
    }
    if mode == "API":
        return api_request("POST", f"{backend_url}/runs/{run_id}/exports/markdown", payload)
    return export_markdown_report(
        LOCAL_STORE,
        run_id,
        base_run_id=base_run_id,
        include_annotations=include_annotations,
        include_unpinned_issues=include_unpinned_issues,
        max_issues=max_issues,
    )


def make_flame_df(samples: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for sample in samples:
        stack = sample.get("stack", [])
        for depth, frame in enumerate(stack):
            rows.append(
                {
                    "frame": frame,
                    "parent": stack[depth - 1] if depth > 0 else "",
                    "value": sample.get("value", 0),
                    "profile_kind": sample.get("profile_kind", "cpu"),
                    "route": sample.get("route"),
                }
            )
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return df.groupby(["frame", "parent", "profile_kind", "route"], as_index=False)["value"].sum()


def render_problem_summary(summary: dict[str, Any], issues: pd.DataFrame, symbols: pd.DataFrame, route_metrics: list[dict[str, Any]]) -> None:
    section_heading("오늘 볼 결론", "issue")
    render_reading_order()

    priority_issues = prepare_priority_issues(issues)
    top_issue = priority_issues.iloc[0].to_dict() if not priority_issues.empty else None
    top_symbol = symbols.iloc[0].to_dict() if not symbols.empty else None
    route_df = pd.DataFrame(route_metrics)
    top_route = (
        route_df.sort_values(["p95_ms", "hot_score"], ascending=False).iloc[0].to_dict()
        if not route_df.empty and "p95_ms" in route_df.columns
        else None
    )

    cols = st.columns([1.2, 1.0, 1.0])
    with cols[0]:
        if top_issue:
            st.markdown(
                f"""
                <div class="pb-action-card">
                    <strong>1순위 issue: {escape(friendly_issue_kind(top_issue.get('issue_kind')))}</strong>
                    <div class="pb-muted">위치: {escape(str(top_issue.get('target_ref', 'unknown')))}</div>
                    <div class="pb-muted">판단: {escape(str(top_issue.get('score_reading', '')))}</div>
                    <div class="pb-muted">{escape(str(top_issue.get('why_check', '')))}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="pb-action-card"><strong>issue 없음</strong><div class="pb-muted">현재 run에서 자동 탐지된 issue가 없습니다.</div></div>',
                unsafe_allow_html=True,
            )
    with cols[1]:
        if top_symbol:
            hot_score = float(top_symbol.get("hot_score", 0.0))
            st.markdown(
                f"""
                <div class="pb-action-card">
                    <strong>코드 후보</strong>
                    <div class="pb-muted">{escape(str(top_symbol.get('qualname') or top_symbol.get('symbol_id')))}</div>
                    <div class="pb-muted">hot_score {hot_score:.1f} = {escape(hot_score_reading(hot_score))}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="pb-action-card"><strong>코드 후보 없음</strong><div class="pb-muted">코드 hotspot 후보가 없습니다.</div></div>',
                unsafe_allow_html=True,
            )
    with cols[2]:
        if top_route:
            st.markdown(
                f"""
                <div class="pb-action-card">
                    <strong>요청 경로 후보</strong>
                    <div class="pb-muted">{escape(str(top_route.get('route')))}</div>
                    <div class="pb-muted">P95 {float(top_route.get('p95_ms', 0.0)):.1f} ms = 높을수록 느림</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="pb-action-card"><strong>route metric 없음</strong><div class="pb-muted">정적 분석 run에서는 비어 있을 수 있습니다.</div></div>',
                unsafe_allow_html=True,
            )

    metric_cols = st.columns(4)
    metric_cols[0].metric(
        "CPU total",
        f"{summary.get('cpu_total_pct', 0):.1f}%",
        help=TERM_HELP["cpu"],
        border=True,
    )
    metric_cols[1].metric(
        "Peak alloc",
        f"{summary.get('peak_alloc_mb', 0):.1f} MB",
        help=TERM_HELP["alloc"],
        border=True,
    )
    metric_cols[2].metric(
        "P95",
        f"{summary.get('p95_ms', 0):.1f} ms",
        help=TERM_HELP["p95"],
        border=True,
    )
    metric_cols[3].metric(
        "Issues",
        int(summary.get("total_issues", 0)),
        help=TERM_HELP["issue"],
        border=True,
    )


def issue_column_config() -> dict[str, Any]:
    return {
        "easy_issue": st.column_config.TextColumn("쉬운 이름", help="issue_kind를 사람이 읽기 쉬운 말로 바꾼 이름입니다."),
        "issue_kind": st.column_config.TextColumn("issue_kind", help=TERM_HELP["issue"]),
        "target_ref": st.column_config.TextColumn("위치", help="문제가 연결된 route, 함수, 파일, 줄입니다."),
        "score": st.column_config.NumberColumn("위험도 score", help=TERM_HELP["score"]),
        "score_reading": st.column_config.TextColumn("score 해석", help="score가 높을수록 좋은 것이 아니라 위험하거나 먼저 확인할 가능성이 큽니다."),
        "severity": st.column_config.TextColumn("severity", help=TERM_HELP["severity"]),
        "why_check": st.column_config.TextColumn("먼저 보는 이유", help="초보자도 판단할 수 있도록 ProfBoard가 붙인 해석입니다."),
        "hot_score": st.column_config.NumberColumn("코드 의심도 hot_score", help=TERM_HELP["hot_score"]),
        "hot_score_reading": st.column_config.TextColumn("hot_score 해석", help="hot_score가 높을수록 병목 후보로 먼저 확인합니다."),
        "cpu_pct": st.column_config.NumberColumn("cpu_pct", help=TERM_HELP["cpu"]),
        "alloc_mb": st.column_config.NumberColumn("alloc_mb", help=TERM_HELP["alloc"]),
        "wall_ms": st.column_config.NumberColumn("wall_ms", help="실제 흐른 시간 기준으로 관측한 시간입니다."),
    }


def render_overview(mode: str, backend_url: str, run_id: str, bundle: dict[str, Any]) -> None:
    meta = bundle["meta"]
    summary = bundle["summary"]
    issues = _prepare_issues_frame(bundle["issues"])
    route_metrics = bundle.get("route_metrics") or []
    symbol_metrics = pd.DataFrame(bundle["code_map"]["symbol_metrics"])
    symbols = pd.DataFrame(bundle["code_map"]["symbols"])
    if symbols.empty:
        symbols = pd.DataFrame(columns=["symbol_id", "qualname", "kind", "file_path"])
    else:
        for column in ["symbol_id", "qualname", "kind", "file_path"]:
            if column not in symbols.columns:
                symbols[column] = ""
        symbols = symbols[["symbol_id", "qualname", "kind", "file_path"]]
    if symbol_metrics.empty:
        symbol_metrics = pd.DataFrame(columns=["symbol_id", "cpu_pct", "wall_ms", "alloc_mb", "hot_score"])

    merged = symbol_metrics.merge(symbols, on="symbol_id", how="outer")
    for column in ["symbol_id", "qualname", "kind", "file_path"]:
        if column not in merged.columns:
            merged[column] = ""
        merged[column] = merged[column].fillna("")
    for column in ["cpu_pct", "wall_ms", "alloc_mb", "hot_score"]:
        if column not in merged.columns:
            merged[column] = 0.0
        merged[column] = merged[column].fillna(0.0)
    merged = merged.sort_values("hot_score", ascending=False, kind="stable") if not merged.empty else merged

    st.subheader(f"Run: {meta['run_id']}")
    render_score_legend()
    render_problem_summary(summary, issues, merged, route_metrics)
    render_term_guide()

    left, right = st.columns([1.1, 1.4])
    with left:
        with st.container(border=True):
            section_heading("문제 후보: 높을수록 먼저 확인", "score")
            if issues.empty:
                st.info("issues 없음", icon=":material/check_circle:")
            else:
                priority_issues = prepare_priority_issues(issues)
                display_cols = [
                    "pinned",
                    "easy_issue",
                    "target_ref",
                    "score_reading",
                    "score",
                    "severity",
                    "why_check",
                    "annotation_status",
                    "summary",
                ]
                st.dataframe(
                    priority_issues[display_cols],
                    use_container_width=True,
                    hide_index=True,
                    column_config=issue_column_config(),
                )
                with st.expander("원본 issue 상세", icon=":material/table_view:"):
                    raw_cols = [
                        "pinned",
                        "issue_key",
                        "issue_kind",
                        "target_ref",
                        "score",
                        "severity",
                        "annotation_status",
                        "summary",
                        "annotation_note",
                        "annotation_labels",
                    ]
                    st.dataframe(
                        priority_issues[raw_cols],
                        use_container_width=True,
                        hide_index=True,
                        column_config=issue_column_config(),
                    )
    with right:
        with st.container(border=True):
            section_heading("코드 후보: 높을수록 의심", "hot_score")
            if merged.empty:
                st.info("symbol data 없음", icon=":material/info:")
            else:
                merged["hot_score_reading"] = merged["hot_score"].apply(hot_score_reading)
                st.dataframe(
                    merged[["qualname", "hot_score_reading", "hot_score", "kind", "file_path", "cpu_pct", "wall_ms", "alloc_mb"]].head(12),
                    use_container_width=True,
                    hide_index=True,
                    column_config=issue_column_config(),
                )
                fig = px.bar(
                    merged.head(10),
                    x="hot_score",
                    y="qualname",
                    orientation="h",
                    title="코드 의심도: 높을수록 먼저 확인",
                    hover_data=["cpu_pct", "wall_ms", "alloc_mb", "kind"],
                )
                fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=420, margin=dict(l=10, r=10, t=55, b=10))
                st.plotly_chart(fig, use_container_width=True)

    route_df = pd.DataFrame(route_metrics)
    if not route_df.empty:
        with st.container(border=True):
            section_heading("요청 경로 지연", "route")
            route_cols = [
                col
                for col in [
                    "route",
                    "method",
                    "request_count",
                    "p50_ms",
                    "p95_ms",
                    "p99_ms",
                    "max_ms",
                    "cpu_pct",
                    "alloc_mb",
                    "issue_count",
                    "hot_score",
                ]
                if col in route_df.columns
            ]
            st.caption("P95가 높은 route는 실제 사용자가 느끼는 느린 요청일 가능성이 큽니다.")
            if "hot_score" in route_df.columns:
                route_df["hot_score_reading"] = route_df["hot_score"].apply(hot_score_reading)
                route_cols.insert(route_cols.index("hot_score"), "hot_score_reading")
            st.dataframe(
                route_df[route_cols].sort_values(["p95_ms", "hot_score"], ascending=False),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "route": st.column_config.TextColumn("route", help=TERM_HELP["route"]),
                    "p50_ms": st.column_config.NumberColumn("p50_ms", help="절반의 요청이 이 시간 이하로 끝났다는 뜻입니다."),
                    "p95_ms": st.column_config.NumberColumn("p95_ms", help=TERM_HELP["p95"]),
                    "hot_score": st.column_config.NumberColumn("코드 의심도 hot_score", help=TERM_HELP["hot_score"]),
                    "hot_score_reading": st.column_config.TextColumn("hot_score 해석", help="높을수록 route 병목 후보로 먼저 확인합니다."),
                    "cpu_pct": st.column_config.NumberColumn("cpu_pct", help=TERM_HELP["cpu"]),
                    "alloc_mb": st.column_config.NumberColumn("alloc_mb", help=TERM_HELP["alloc"]),
                },
            )

    st.markdown("### Issue annotations")
    if issues.empty:
        st.info("issue 없음")
    else:
        ordered = prepare_priority_issues(issues).reset_index(drop=True)
        issue_keys = ordered["issue_key"].tolist()

        def issue_label(issue_key: str) -> str:
            row = ordered[ordered["issue_key"] == issue_key].iloc[0]
            pinned_flag = "📌 " if bool(row.get("pinned")) else ""
            return f"{pinned_flag}{friendly_issue_kind(row['issue_kind'])} | {row['target_ref']} | score {float(row.get('score', 0.0)):.1f}"

        selected_issue_key = st.selectbox(
            "select issue",
            issue_keys,
            format_func=issue_label,
            key=f"issue_select_{run_id}",
            help="메모를 남기거나 고정할 문제 후보를 선택합니다.",
        )
        selected_row = ordered[ordered["issue_key"] == selected_issue_key].iloc[0]
        annotation = selected_row.get("annotation") if isinstance(selected_row.get("annotation"), dict) else {}
        st.caption(f"선택한 문제: {selected_row.get('why_check', '')}")
        with st.form(f"issue_annotation_form_{run_id}"):
            note = st.text_area("note", value=str(annotation.get("note") or ""), height=120, help="조사 내용이나 다음 액션을 적습니다.")
            status_options = ["open", "acknowledged", "resolved", "ignored"]
            current_status = str(annotation.get("status") or "open")
            status_index = status_options.index(current_status) if current_status in status_options else 0
            status = st.selectbox("status", status_options, index=status_index, help="문제 후보의 처리 상태입니다.")
            labels_default = ", ".join(str(label) for label in annotation.get("labels") or [])
            labels_text = st.text_input("labels", value=labels_default, help="쉼표로 구분한 팀 내 분류 라벨입니다.")
            pinned = st.checkbox("pinned", value=bool(selected_row.get("pinned")), help="계속 추적할 문제 후보이면 고정합니다.")
            saved = st.form_submit_button("Save annotation")
            if saved:
                labels = [label.strip() for label in labels_text.split(",") if label.strip()]
                save_issue_annotation(
                    mode,
                    backend_url,
                    run_id,
                    selected_issue_key,
                    note=note,
                    status=status,
                    labels=labels,
                    pinned=pinned,
                )
                st.cache_data.clear()
                st.session_state.pop(f"markdown_export_result_{run_id}", None)
                st.success("annotation saved")
                st.rerun()
        delete_cols = st.columns([1, 4])
        with delete_cols[0]:
            if st.button("Delete annotation", key=f"delete_annotation_{run_id}_{selected_issue_key}"):
                delete_issue_annotation_action(mode, backend_url, run_id, selected_issue_key)
                st.cache_data.clear()
                st.session_state.pop(f"markdown_export_result_{run_id}", None)
                st.success("annotation deleted")
                st.rerun()

    st.markdown("### Markdown Export")
    if st.button("Export markdown", key=f"export_markdown_{run_id}"):
        result = export_markdown_action(mode, backend_url, run_id)
        st.session_state[f"markdown_export_result_{run_id}"] = result
        st.cache_data.clear()
        st.success("markdown exported")
        st.rerun()

    export_result = st.session_state.get(f"markdown_export_result_{run_id}")
    if isinstance(export_result, dict):
        st.caption(f"Exported to {export_result.get('artifact_path')}")
        with st.expander("Markdown preview", expanded=False):
            st.code(export_result.get("markdown", ""), language="markdown")
            if export_result.get("baseline_selection"):
                st.json(export_result["baseline_selection"])


def _collect_profile_samples(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...], str, float]] = set()
    for key in ["flame_cpu", "flame_wall", "flame_alloc"]:
        for sample in bundle.get(key, {}).get("samples", []):
            stack = tuple(str(frame) for frame in sample.get("stack") or [])
            identity = (
                str(sample.get("profile_kind") or ""),
                stack,
                str(sample.get("route") or ""),
                _safe_float(sample.get("value")),
            )
            if identity in seen:
                continue
            seen.add(identity)
            samples.append(sample)
    return samples


def _route_options(bundle: dict[str, Any], samples: list[dict[str, Any]]) -> list[str]:
    routes = {
        str(metric.get("route"))
        for metric in bundle.get("route_metrics") or []
        if metric.get("route")
    }
    routes.update(str(sample.get("route")) for sample in samples if sample.get("route"))
    routes = {route for route in routes if route and route.lower() != "none"}
    return ["All APIs", *sorted(routes)]


def _frame_keys(value: Any) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    keys = {text, text.split("::")[-1], text.split(".")[-1], text.replace("::", ".")}
    return [key for key in keys if key]


def _build_symbol_frame_index(symbols: pd.DataFrame) -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    for _, row in symbols.iterrows():
        symbol_id = str(row.get("symbol_id") or "")
        if not symbol_id:
            continue
        for column in ["name", "qualname"]:
            for key in _frame_keys(row.get(column)):
                index.setdefault(key, set()).add(symbol_id)
    return index


def _symbol_ids_for_frame(frame: Any, symbol_index: dict[str, set[str]]) -> set[str]:
    frame_text = str(frame or "").strip()
    if not frame_text or frame_text.startswith("request:"):
        return set()
    matches: set[str] = set()
    for key in _frame_keys(frame_text):
        matches.update(symbol_index.get(key, set()))
    return matches


def _focused_symbol_ids(samples: list[dict[str, Any]], selected_route: str, symbol_index: dict[str, set[str]]) -> set[str]:
    if selected_route == "All APIs":
        return set()
    focused: set[str] = set()
    for sample in samples:
        if str(sample.get("route") or "") != selected_route:
            continue
        for frame in sample.get("stack") or []:
            focused.update(_symbol_ids_for_frame(frame, symbol_index))
    return focused


def _runtime_flow_edges(
    samples: list[dict[str, Any]],
    selected_route: str,
    symbol_index: dict[str, set[str]],
) -> list[dict[str, Any]]:
    edge_index: dict[tuple[str, str], dict[str, Any]] = {}
    for sample in samples:
        route = str(sample.get("route") or "")
        if selected_route != "All APIs" and route != selected_route:
            continue
        stack_symbol_groups = [
            _symbol_ids_for_frame(frame, symbol_index)
            for frame in sample.get("stack") or []
        ]
        stack_symbol_groups = [group for group in stack_symbol_groups if group]
        for src_group, dst_group in zip(stack_symbol_groups, stack_symbol_groups[1:]):
            for src_symbol_id in src_group:
                for dst_symbol_id in dst_group:
                    if src_symbol_id == dst_symbol_id:
                        continue
                    key = (src_symbol_id, dst_symbol_id)
                    row = edge_index.setdefault(
                        key,
                        {
                            "src_symbol_id": src_symbol_id,
                            "dst_symbol_id": dst_symbol_id,
                            "edge_kind": "runtime_flow",
                            "sample_count": 0,
                            "routes": set(),
                        },
                    )
                    row["sample_count"] += 1
                    if route:
                        row["routes"].add(route)
    return [
        {
            **row,
            "routes": sorted(row["routes"]),
        }
        for row in edge_index.values()
    ]


def _combine_graph_edges(
    static_edges: pd.DataFrame,
    runtime_edges: list[dict[str, Any]],
    hot_by_symbol_id: dict[str, float],
) -> pd.DataFrame:
    edge_index: dict[tuple[str, str], dict[str, Any]] = {}

    def add_edge(src_symbol_id: Any, dst_symbol_id: Any, edge_kind: str, sample_count: int = 0, routes: list[str] | None = None) -> None:
        src = str(src_symbol_id or "")
        dst = str(dst_symbol_id or "")
        if not src or not dst:
            return
        key = (src, dst)
        hot_score = max(hot_by_symbol_id.get(src, 0.0), hot_by_symbol_id.get(dst, 0.0))
        row = edge_index.setdefault(
            key,
            {
                "src_symbol_id": src,
                "dst_symbol_id": dst,
                "edge_kinds": set(),
                "sample_count": 0,
                "routes": set(),
                "edge_hot_score": 0.0,
            },
        )
        row["edge_kinds"].add(edge_kind)
        row["sample_count"] += sample_count
        row["routes"].update(routes or [])
        row["edge_hot_score"] = max(row["edge_hot_score"], hot_score, min(100.0, sample_count * 12.0))

    if not static_edges.empty:
        for _, row in static_edges.iterrows():
            add_edge(row.get("src_symbol_id"), row.get("dst_symbol_id"), str(row.get("edge_kind") or "static"))
    for row in runtime_edges:
        add_edge(
            row.get("src_symbol_id"),
            row.get("dst_symbol_id"),
            str(row.get("edge_kind") or "runtime_flow"),
            sample_count=_safe_int(row.get("sample_count")),
            routes=list(row.get("routes") or []),
        )

    return pd.DataFrame(
        [
            {
                "src_symbol_id": row["src_symbol_id"],
                "dst_symbol_id": row["dst_symbol_id"],
                "edge_kind": " + ".join(sorted(row["edge_kinds"])),
                "sample_count": row["sample_count"],
                "routes": sorted(row["routes"]),
                "edge_hot_score": row["edge_hot_score"],
            }
            for row in edge_index.values()
        ]
    )


def _code_map_allowed_nodes(
    merged: pd.DataFrame,
    graph_edges: pd.DataFrame,
    focused_ids: set[str],
    selected_route: str,
) -> set[str]:
    if selected_route == "All APIs" or not focused_ids:
        return set(merged.sort_values("hot_score", ascending=False).head(18)["symbol_id"].astype(str).tolist())
    neighbors = set(focused_ids)
    if not graph_edges.empty:
        connected = graph_edges[
            graph_edges["src_symbol_id"].isin(focused_ids) | graph_edges["dst_symbol_id"].isin(focused_ids)
        ]
        neighbors.update(connected["src_symbol_id"].astype(str).tolist())
        neighbors.update(connected["dst_symbol_id"].astype(str).tolist())
    return neighbors


def _node_shape(kind: Any) -> str:
    kind_text = str(kind or "")
    if kind_text == "route":
        return "octagon"
    if kind_text == "class":
        return "folder"
    if kind_text == "method":
        return "component"
    return "box"


def _edge_color(score: Any, *, focused: bool) -> str:
    if not focused:
        return "#cbd5e1"
    numeric_score = _safe_float(score)
    if numeric_score >= 80:
        return "#dc2626"
    if numeric_score >= 60:
        return "#ea580c"
    if numeric_score >= 30:
        return "#ca8a04"
    return "#64748b"


def render_code_map(bundle: dict[str, Any]) -> None:
    symbols_df = pd.DataFrame(bundle["code_map"]["symbols"])
    edges_df = pd.DataFrame(bundle["code_map"]["edges"])
    metrics_df = pd.DataFrame(bundle["code_map"]["symbol_metrics"])
    samples = _collect_profile_samples(bundle)
    git_diff = bundle["code_map"].get("git_diff") or {}
    changed_symbol_ids = set(git_diff.get("changed_symbol_ids") or [])
    changed_file_paths = [str(path) for path in git_diff.get("changed_file_paths") or []]

    section_heading("코드 Flow Graph", "symbol")
    st.markdown(
        "노드 색과 테두리는 코드 병목 의심도를, edge 색과 굵기는 연결 구간의 의심도를 보여줍니다. "
        "API를 선택하면 해당 API에서 관측된 호출 흐름만 강하게 표시합니다."
    )
    route_options = _route_options(bundle, samples)
    if st.session_state.get("api_route_focus") not in route_options:
        st.session_state["api_route_focus"] = "All APIs"
    selected_route = st.selectbox(
        "API route focus",
        route_options,
        index=0,
        key="api_route_focus",
        help="특정 API를 고르면 profile sample의 route와 stack을 기준으로 연결된 코드 흐름을 강조합니다.",
    )

    if symbols_df.empty:
        st.info("symbol data 없음. Live Test run처럼 route metric만 있는 경우 Overview의 요청 경로 지연을 먼저 확인하세요.")
        return

    if metrics_df.empty:
        metrics_df = pd.DataFrame(columns=["symbol_id", "cpu_pct", "wall_ms", "alloc_mb", "hot_score"])
    merged = symbols_df.merge(metrics_df, on="symbol_id", how="left")
    for column in ["symbol_id", "name", "qualname", "kind", "file_path"]:
        if column not in merged.columns:
            merged[column] = ""
        merged[column] = merged[column].fillna("")
    for column in ["cpu_pct", "wall_ms", "alloc_mb", "hot_score"]:
        if column not in merged.columns:
            merged[column] = 0.0
        merged[column] = merged[column].fillna(0.0)
    for column in ["start_line", "end_line"]:
        if column not in merged.columns:
            merged[column] = 0
        merged[column] = merged[column].fillna(0)
    merged["hot_score_reading"] = merged["hot_score"].apply(hot_score_reading)

    def is_changed(row: pd.Series) -> bool:
        symbol_id = str(row.get("symbol_id", ""))
        if symbol_id in changed_symbol_ids:
            return True
        file_path = str(row.get("file_path", ""))
        return any(_path_matches(file_path, changed_path) for changed_path in changed_file_paths)

    hot_by_symbol_id = {
        str(row.get("symbol_id")): _safe_float(row.get("hot_score"))
        for _, row in merged.iterrows()
    }
    symbol_index = _build_symbol_frame_index(merged)
    focused_ids = _focused_symbol_ids(samples, selected_route, symbol_index)
    runtime_edges = _runtime_flow_edges(samples, selected_route, symbol_index)
    graph_edges = _combine_graph_edges(edges_df, runtime_edges, hot_by_symbol_id)
    allowed = _code_map_allowed_nodes(merged, graph_edges, focused_ids, selected_route)
    if not allowed:
        allowed = set(merged.sort_values("hot_score", ascending=False).head(18)["symbol_id"].astype(str).tolist())
    top_nodes = merged[merged["symbol_id"].astype(str).isin(allowed)].sort_values("hot_score", ascending=False)
    edge_rows = (
        graph_edges[
            graph_edges["src_symbol_id"].isin(allowed) & graph_edges["dst_symbol_id"].isin(allowed)
        ]
        if not graph_edges.empty
        else pd.DataFrame(columns=["src_symbol_id", "dst_symbol_id", "edge_kind", "sample_count", "edge_hot_score"])
    )

    st.markdown(
        "**읽는 법:** 빨강/주황 노드와 edge는 먼저 확인합니다. 두꺼운 edge는 그 연결 구간이 더 의심스럽거나 runtime sample에서 더 자주 관측됐다는 뜻입니다. 점선 노드는 최근 변경된 코드입니다."
    )
    if selected_route != "All APIs":
        st.info(f"선택한 API `{selected_route}`와 연결된 노드 {len(focused_ids)}개를 강조합니다.")

    lines = [
        "digraph G {",
        'rankdir="LR";',
        'graph [pad="0.25" nodesep="0.45" ranksep="0.55"];',
        'node [style="rounded,filled" fontname="Arial" fontsize="10"];',
        'edge [fontname="Arial" fontsize="9" arrowsize="0.7"];',
    ]
    for _, row in top_nodes.iterrows():
        symbol_id_text = str(row["symbol_id"])
        is_focused = selected_route == "All APIs" or symbol_id_text in focused_ids
        is_node_changed = is_changed(row)
        hot_score = _safe_float(row.get("hot_score"))
        label = f"{row['name']}\\n{row['kind']}\\nhot={row.get('hot_score', 0):.1f}"
        style_parts = ["rounded", "filled"]
        if is_node_changed:
            style_parts.append("dashed")
        node_penwidth = 4.0 if symbol_id_text in focused_ids else (2.6 if is_node_changed else max(1.0, min(3.0, 1.0 + hot_score / 45.0)))
        border_color = "#0f766e" if symbol_id_text in focused_ids else ("#2563eb" if is_node_changed else "#334155")
        fill_color = hot_color(hot_score) if is_focused else "#e5e7eb"
        font_color = "#111827" if is_focused else "#64748b"
        node_attrs = [
            f'label="{_escape_dot(label)}"',
            f'fillcolor="{fill_color}"',
            f'color="{border_color}"',
            f'fontcolor="{font_color}"',
            f'penwidth="{node_penwidth:.1f}"',
            f'shape="{_node_shape(row.get("kind"))}"',
        ]
        node_attrs.append(f'style="{",".join(style_parts)}"')
        node_attr_text = " ".join(node_attrs)
        symbol_id = _escape_dot(symbol_id_text)
        lines.append(f'"{symbol_id}" [{node_attr_text}];')
    for _, row in edge_rows.iterrows():
        src_id = str(row["src_symbol_id"])
        dst_id = str(row["dst_symbol_id"])
        edge_focused = selected_route == "All APIs" or src_id in focused_ids or dst_id in focused_ids
        edge_hot_score = _safe_float(row.get("edge_hot_score"))
        sample_count = _safe_int(row.get("sample_count"))
        penwidth = 1.0 if not edge_focused else min(6.0, 1.2 + edge_hot_score / 25.0 + sample_count * 0.35)
        edge_label = str(row.get("edge_kind") or "edge")
        if sample_count:
            edge_label = f"{edge_label}\\nsamples={sample_count}"
        src_symbol_id = _escape_dot(src_id)
        dst_symbol_id = _escape_dot(dst_id)
        lines.append(
            f'"{src_symbol_id}" -> "{dst_symbol_id}" '
            f'[label="{_escape_dot(edge_label)}" color="{_edge_color(edge_hot_score, focused=edge_focused)}" '
            f'fontcolor="{_edge_color(edge_hot_score, focused=edge_focused)}" penwidth="{penwidth:.1f}"];'
        )
    lines.append("}")
    st.graphviz_chart("\n".join(lines), use_container_width=True)

    if not edge_rows.empty:
        with st.expander("Graph edge details", expanded=False):
            st.dataframe(
                edge_rows.sort_values(["edge_hot_score", "sample_count"], ascending=False),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "edge_hot_score": st.column_config.NumberColumn("edge 의심도", help="연결된 양쪽 노드의 hot_score와 runtime sample 빈도를 합친 표시용 점수입니다."),
                    "sample_count": st.column_config.NumberColumn("runtime samples", help="profile stack에서 이 연결이 관측된 횟수입니다."),
                },
            )

    if git_diff:
        st.caption(
            f"Git diff: {git_diff.get('changed_file_count', 0)} files, {git_diff.get('changed_symbol_count', 0)} symbols"
        )
        with st.expander("Changed files"):
            changed_files_df = pd.DataFrame(git_diff.get("changed_files") or [])
            required_columns = [col for col in ["path", "status", "additions", "deletions", "previous_path"] if col in changed_files_df.columns]
            if changed_files_df.empty or not required_columns:
                st.info(git_diff.get("reason") or "git diff 없음")
            else:
                st.dataframe(
                    changed_files_df[required_columns],
                    use_container_width=True,
                    hide_index=True,
                )

    section_heading("노드 상세 표", "hot_score")
    st.dataframe(
        top_nodes[["qualname", "hot_score_reading", "hot_score", "kind", "file_path", "start_line", "end_line"]]
        .sort_values("hot_score", ascending=False),
        use_container_width=True,
        hide_index=True,
        column_config=issue_column_config(),
    )


def render_flame(bundle: dict[str, Any]) -> None:
    section_heading("호출 흐름", "flame")
    st.markdown("큰 면적은 더 많은 시간을 쓴 호출입니다. 먼저 큰 블록을 보고, 그 이름을 Overview의 코드 후보와 연결해 보세요.")
    profile_kind = st.radio(
        "profile kind",
        ["cpu", "wall", "alloc"],
        horizontal=True,
        help="cpu는 계산량, wall은 실제 흐른 시간, alloc은 메모리 할당을 뜻합니다.",
    )
    key = {"cpu": "flame_cpu", "wall": "flame_wall", "alloc": "flame_alloc"}[profile_kind]
    samples = bundle[key]["samples"]
    samples = [s for s in samples if s.get("profile_kind") == profile_kind]
    df = make_flame_df(samples)
    if df.empty:
        st.info("flame sample 없음")
        return
    fig = px.sunburst(df, names="frame", parents="parent", values="value", title=f"{profile_kind} flame-like sunburst")
    fig.update_layout(height=700)
    st.plotly_chart(fig, use_container_width=True)
    with st.expander("Raw samples"):
        st.dataframe(pd.DataFrame(samples), use_container_width=True, hide_index=True, column_config=issue_column_config())


def render_line_memory(bundle: dict[str, Any]) -> None:
    line_metrics = bundle["line_metrics"]
    issues = bundle["issues"]
    file_options = collect_line_memory_files(line_metrics, issues)

    section_heading("라인과 메모리", "line_metric")
    st.markdown("특정 파일이 의심되면 file filter를 먼저 고르고, 메모리 누수가 걱정되면 leak risk only를 켜세요.")
    filter_left, filter_right = st.columns([1.7, 0.8])
    with filter_left:
        file_choices = ["All files", *file_options] if file_options else ["All files"]
        selected_file = st.selectbox("file filter", file_choices, index=0, help="보고 싶은 파일만 남겨서 line metric과 issue를 함께 좁힙니다.")
    with filter_right:
        leak_only = st.checkbox("leak risk only", value=False, help=TERM_HELP["leak"])

    selected_files = None if selected_file == "All files" else [selected_file]
    filtered_lines = filter_line_metrics(line_metrics, selected_files=selected_files, leak_only=leak_only)
    filtered_issues = filter_memory_issues(issues, selected_files=selected_files, leak_only=leak_only)
    df = pd.DataFrame(filtered_lines)
    issues_df = pd.DataFrame(filtered_issues)

    st.caption(f"{len(filtered_lines)} line metrics, {len(filtered_issues)} memory issues")

    left, right = st.columns([1.5, 1.0])
    with left:
        section_heading("라인별 신호", "line_metric")
        if df.empty:
            st.info("line metric 없음")
        else:
            fig = px.scatter(
                df,
                x="cpu_pct",
                y="alloc_mb",
                size="wall_ms",
                color="leak_score",
                hover_data=["file_path", "line_no"],
                title="Line hotspot / memory scatter",
            )
            fig.update_layout(height=520)
            st.plotly_chart(fig, use_container_width=True)
    with right:
        section_heading("메모리 문제 후보", "leak")
        if issues_df.empty:
            st.info("issue 없음")
        else:
            issue_view = issues_df.copy()
            issue_view["easy_issue"] = issue_view["issue_kind"].apply(friendly_issue_kind) if "issue_kind" in issue_view.columns else ""
            issue_view["score_reading"] = issue_view["score"].apply(score_reading) if "score" in issue_view.columns else ""
            st.dataframe(
                issue_view[["easy_issue", "target_ref", "score_reading", "score", "summary"]],
                use_container_width=True,
                hide_index=True,
                column_config=issue_column_config(),
            )

    section_heading("라인 metric 원본", "line_metric")
    if df.empty:
        st.info("line metric 없음")
    else:
        st.dataframe(
            df.sort_values(["alloc_mb", "cpu_pct"], ascending=False),
            use_container_width=True,
            hide_index=True,
            column_config=issue_column_config(),
        )


def render_compare(mode: str, backend_url: str, runs: list[dict[str, Any]], current_run_id: str) -> None:
    run_ids = [x["run_id"] for x in runs]
    default_base = run_ids[1] if len(run_ids) > 1 else current_run_id
    section_heading("기준과 비교", "baseline")
    st.markdown("CPU, P95, 메모리, issue score의 delta가 양수면 대체로 더 나빠진 신호입니다. 단, 요청 수 증가 같은 맥락은 함께 확인하세요.")
    base_run_id = st.selectbox(
        "base run",
        run_ids,
        index=run_ids.index(default_base) if default_base in run_ids else 0,
        help=TERM_HELP["baseline"],
    )
    regression_only = st.checkbox("regression only", value=False, help=TERM_HELP["regression"])
    if not base_run_id or not current_run_id:
        st.info("run 선택 필요")
        return
    if base_run_id == current_run_id:
        st.info("base run과 current run은 달라야 합니다")
        return
    result = compare_bundle(mode, backend_url, base_run_id, current_run_id)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("CPU Δ", f"{result['summary']['cpu_total_delta_pct']:.1f}%", help=f"{TERM_HELP['cpu']} {TERM_HELP['delta']}", border=True)
    c2.metric("Peak alloc Δ", f"{result['summary']['alloc_peak_delta_mb']:.1f} MB", help=f"{TERM_HELP['alloc']} {TERM_HELP['delta']}", border=True)
    c3.metric("P95 Δ", f"{result['summary']['p95_delta_ms']:.1f} ms", help=f"{TERM_HELP['p95']} {TERM_HELP['delta']}", border=True)
    c4.metric("Issue count Δ", f"{result['summary']['issue_count_delta']:.0f}", help=f"{TERM_HELP['issue']} {TERM_HELP['delta']}", border=True)

    symbol_rows = filter_compare_symbol_deltas(result["symbol_deltas"], regression_only=regression_only)
    issue_rows = filter_compare_issue_deltas(result["issue_deltas"], regression_only=regression_only)
    symbol_df = pd.DataFrame(symbol_rows)
    issue_df = pd.DataFrame(issue_rows)

    st.caption(f"{len(symbol_rows)} symbol deltas, {len(issue_rows)} issue deltas")

    left, right = st.columns([1.3, 1.0])
    with left:
        section_heading("코드 변화", "delta")
        if symbol_df.empty:
            st.info("regression 없음" if regression_only else "symbol delta 없음")
        else:
            st.dataframe(symbol_df.head(20), use_container_width=True, hide_index=True, column_config=issue_column_config())
            fig = px.bar(symbol_df.head(10), x="hot_score_delta", y="symbol_name", orientation="h", title="나빠진 코드 후보")
            fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=460)
            st.plotly_chart(fig, use_container_width=True)
    with right:
        section_heading("문제 변화", "regression")
        if issue_df.empty:
            st.info("regression 없음" if regression_only else "issue delta 없음")
        else:
            st.dataframe(issue_df.head(20), use_container_width=True, hide_index=True, column_config=issue_column_config())


def _default_live_base_url(meta: dict[str, Any]) -> str:
    target = str(meta.get("target") or "").strip()
    if target.startswith(("http://", "https://")):
        return target
    return "http://127.0.0.1:8000"


def _default_live_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"live_probe_{stamp}"


def _parse_live_request_lines(paths_text: str, default_method: str) -> list[dict[str, Any]]:
    requests_payload: list[dict[str, Any]] = []
    for raw_line in paths_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(maxsplit=1)
        method = default_method.upper()
        path = line
        if len(parts) == 2 and parts[0].upper() in HTTP_METHODS:
            method = parts[0].upper()
            path = parts[1].strip()
        if path.startswith(("http://", "https://")):
            raise ValueError("request path에는 전체 URL 대신 /health 같은 path만 입력하세요.")
        if not path.startswith("/"):
            path = f"/{path}"
        requests_payload.append({"method": method, "path": path, "headers": {}, "json": None, "body": None})
    if not requests_payload:
        raise ValueError("최소 1개의 request path가 필요합니다.")
    return requests_payload


def run_live_test_action(backend_url: str, payload: dict[str, Any]) -> dict[str, Any]:
    return api_request("POST", f"{backend_url}/scenarios/replay", payload)


def render_live_test(
    mode: str,
    backend_url: str,
    runs: list[dict[str, Any]],
    current_run_id: str,
    bundle: dict[str, Any],
) -> None:
    section_heading("Live Test", "live_test")
    st.markdown(
        "실행 중인 서버에 같은 요청을 여러 번 보내고, 그 결과를 새 run으로 저장합니다. "
        "생성된 run은 Overview와 Compare에서 바로 확인할 수 있습니다."
    )
    st.caption("예: `/health`, `/api/items`, 또는 `POST /api/search`처럼 한 줄에 하나씩 입력합니다.")

    if mode != "API":
        st.info("Live Test는 API 모드에서만 실행됩니다. 사이드바에서 mode를 API로 바꾸세요.")
        return

    if "live_run_id_default" not in st.session_state:
        st.session_state["live_run_id_default"] = _default_live_run_id()

    run_ids = [x["run_id"] for x in runs]
    baseline_options = ["No baseline", *run_ids]
    baseline_index = baseline_options.index(current_run_id) if current_run_id in baseline_options else 0
    default_base_url = _default_live_base_url(bundle["meta"])

    result = st.session_state.get("live_test_result")
    if isinstance(result, dict):
        st.success(f"최근 Live Test run 생성: {result.get('run_id')}")
        result_cols = st.columns(4)
        result_cols[0].metric("Requests", int(result.get("request_count", 0)))
        result_cols[1].metric("Attempts", int(result.get("attempt_count", 0)))
        result_cols[2].metric("Routes", int(result.get("route_metric_count", 0)))
        result_cols[3].metric("Issues", int(result.get("issue_count", 0)))

    with st.form("live_test_form"):
        left, right = st.columns([1.2, 0.8])
        with left:
            base_url = st.text_input(
                "live base URL",
                value=default_base_url,
                help="테스트할 서버 주소입니다. 예: http://127.0.0.1:8000",
            )
            paths_text = st.text_area(
                "live request paths",
                value="/",
                height=130,
                help="한 줄에 하나씩 path를 입력합니다. 줄 앞에 GET, POST 같은 method를 붙일 수 있습니다.",
            )
        with right:
            default_method = st.selectbox(
                "live default method",
                HTTP_METHODS[:5],
                index=0,
                help="path 줄에 method를 쓰지 않았을 때 사용할 HTTP method입니다.",
            )
            repeat = st.number_input(
                "live repeat",
                min_value=1,
                max_value=100,
                value=5,
                step=1,
                help="각 request path를 몇 번 반복할지 정합니다. 반복하면 우연한 느림과 지속적인 느림을 구분하기 쉽습니다.",
            )
            timeout_seconds = st.number_input(
                "live timeout seconds",
                min_value=1,
                max_value=300,
                value=10,
                step=1,
                help="요청 하나가 기다릴 최대 시간입니다.",
            )
            live_baseline = st.selectbox(
                "live baseline run",
                baseline_options,
                index=baseline_index,
                help=TERM_HELP["baseline"],
            )
        meta_left, meta_right = st.columns([1.0, 1.0])
        with meta_left:
            live_run_id = st.text_input(
                "live run id",
                value=str(st.session_state["live_run_id_default"]),
                help="비워두면 백엔드가 자동 생성합니다. 같은 값으로 다시 실행하면 기존 run과 충돌할 수 있습니다.",
            )
        with meta_right:
            scenario = st.text_input(
                "live scenario",
                value="live_probe",
                help="같은 종류의 테스트를 묶는 이름입니다. Compare와 baseline 선택에 도움이 됩니다.",
            )

        submitted = st.form_submit_button("Run live test")
        if submitted:
            try:
                requests_payload = _parse_live_request_lines(paths_text, str(default_method))
                baseline_run_id = None if live_baseline == "No baseline" else str(live_baseline)
                run_id_value = live_run_id.strip() or None
                scenario_value = scenario.strip() or "live_probe"
                payload = {
                    "base_url": base_url.rstrip("/"),
                    "requests": requests_payload,
                    "repeat": int(repeat),
                    "timeout_seconds": int(timeout_seconds),
                    "run_id": run_id_value,
                    "label": run_id_value or scenario_value,
                    "scenario": scenario_value,
                    "target": base_url.rstrip("/"),
                    "base_run_id": baseline_run_id,
                }
                new_result = run_live_test_action(backend_url, payload)
            except Exception as exc:
                st.error(f"Live Test 실패: {exc}")
            else:
                st.session_state["live_test_result"] = new_result
                st.session_state["preferred_run_id"] = str(new_result.get("run_id") or "")
                st.session_state["live_run_id_default"] = _default_live_run_id()
                st.cache_data.clear()
                st.rerun()


def _prepare_issues_frame(issues: list[dict[str, Any]]) -> pd.DataFrame:
    df = pd.DataFrame(issues)
    if df.empty:
        return df
    if "annotation" not in df.columns:
        df["annotation"] = None
    if "issue_key" not in df.columns:
        df["issue_key"] = ""
    if "pinned" not in df.columns:
        df["pinned"] = False
    df["annotation_status"] = df["annotation"].apply(lambda value: value.get("status", "") if isinstance(value, dict) else "")
    df["annotation_note"] = df["annotation"].apply(lambda value: value.get("note", "") if isinstance(value, dict) else "")
    df["annotation_labels"] = df["annotation"].apply(
        lambda value: ", ".join(str(label) for label in value.get("labels", [])) if isinstance(value, dict) else ""
    )
    return df.fillna("")


def _escape_dot(label: str) -> str:
    return label.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _path_matches(left: str, right: str) -> bool:
    left_norm = left.replace("\\", "/").strip("/")
    right_norm = right.replace("\\", "/").strip("/")
    return (
        left_norm == right_norm
        or left_norm.endswith(f"/{right_norm}")
        or right_norm.endswith(f"/{left_norm}")
    )


def main() -> None:
    render_dashboard_css()
    st.title("ProfBoard MVP")
    render_app_hero()
    render_screen_guide()

    with st.sidebar:
        st.header("설정", divider="gray")
        mode = st.radio(
            "mode",
            ["API", "Local"],
            index=0,
            horizontal=True,
            help="API는 실행 중인 백엔드에서 run을 읽고, Local은 저장소의 runs 디렉터리를 직접 읽습니다.",
        )
        backend_url = st.text_input("backend url", value=DEFAULT_BACKEND, help="API 모드에서 사용할 ProfBoard 백엔드 주소입니다.")
        if st.button("demo runs 생성(API)", icon=":material/database:", use_container_width=True):
            try:
                requests.post(f"{backend_url}/runs/demo", json={"overwrite": True}, timeout=20)
                st.success("demo runs 생성 완료")
                st.cache_data.clear()
            except Exception as e:
                st.error(str(e))

    try:
        runs = list_runs(mode, backend_url)
    except Exception as e:
        st.error(f"runs 조회 실패: {e}")
        return

    if not runs:
        st.warning("runs가 없습니다. 먼저 demo 데이터를 생성하세요.")
        return

    run_ids = [x["run_id"] for x in runs]
    default_run = "demo_target" if "demo_target" in run_ids else run_ids[0]
    preferred_run = st.session_state.pop("preferred_run_id", None)
    if preferred_run in run_ids:
        default_run = str(preferred_run)
    if st.session_state.get("current_run_select") not in run_ids:
        st.session_state["current_run_select"] = default_run
    elif preferred_run in run_ids:
        st.session_state["current_run_select"] = str(preferred_run)
    current_run_id = st.sidebar.selectbox(
        "current run",
        run_ids,
        index=run_ids.index(st.session_state["current_run_select"]),
        key="current_run_select",
        help="화면에서 분석할 실행 결과입니다. 방금 analyze/static이나 profiles/ingest로 만든 run을 고르세요.",
    )
    bundle = load_run_bundle(mode, backend_url, current_run_id)

    tabs = st.tabs(["Overview", "Code Map", "Flame", "Line & Memory", "Compare", "Live Test"])
    with tabs[0]:
        render_overview(mode, backend_url, current_run_id, bundle)
    with tabs[1]:
        render_code_map(bundle)
    with tabs[2]:
        render_flame(bundle)
    with tabs[3]:
        render_line_memory(bundle)
    with tabs[4]:
        render_compare(mode, backend_url, runs, current_run_id)
    with tabs[5]:
        render_live_test(mode, backend_url, runs, current_run_id, bundle)


if __name__ == "__main__":
    main()
