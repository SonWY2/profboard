from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend.app.services.route_metrics import build_route_metrics
from backend.app.services.scoring import compute_hot_score, severity_from_score
from backend.app.services.static_analyzer import StaticAnalyzer
from backend.app.storage.run_store import RunStore


EXAMPLE_APP = Path(__file__).resolve().parents[3] / "examples" / "fastapi_app"


def _symbol_id_by_name(symbols: list[dict[str, Any]]) -> dict[str, str]:
    return {s["qualname"]: s["symbol_id"] for s in symbols if s["kind"] in {"function", "route", "method"}}


def build_demo_runs(store: RunStore, overwrite: bool = True) -> list[str]:
    analyzer = StaticAnalyzer()
    base_payload = analyzer.analyze(EXAMPLE_APP, run_id="demo_base")
    symbols = base_payload["symbols"]
    edges = base_payload["edges"]
    id_by_name = _symbol_id_by_name(symbols)

    targets = {
        "search": next((k for k in id_by_name if k.endswith("services.py::search")), None),
        "rerank": next((k for k in id_by_name if k.endswith("services.py::rerank_candidates")), None),
        "score": next((k for k in id_by_name if k.endswith("services.py::score_candidate")), None),
        "build_embedding": next((k for k in id_by_name if k.endswith("services.py::build_embedding_batch")), None),
        "append_cache": next((k for k in id_by_name if k.endswith("cache.py::append_embedding_cache")), None),
        "route": next((k for k in id_by_name if k.endswith("main.py::search_endpoint")), None),
    }

    def make_metrics(run_kind: str) -> list[dict[str, Any]]:
        metrics = []
        for s in symbols:
            if s["kind"] not in {"function", "route", "method"}:
                continue
            cpu = 2.0
            wall = 6.0
            alloc = 1.0
            invocations = 80
            qual = s["qualname"]
            if qual == targets["route"]:
                cpu, wall, alloc, invocations = (5.0, 26.0, 3.0, 200)
            elif qual == targets["search"]:
                cpu, wall, alloc, invocations = (12.0, 38.0, 5.0, 200)
            elif qual == targets["rerank"]:
                cpu, wall, alloc, invocations = (29.0, 54.0, 7.0, 200)
            elif qual == targets["score"]:
                cpu, wall, alloc, invocations = (19.0, 35.0, 3.0, 200)
            elif qual == targets["build_embedding"]:
                cpu, wall, alloc, invocations = (8.0, 14.0, 28.0, 60)
            elif qual == targets["append_cache"]:
                cpu, wall, alloc, invocations = (3.0, 10.0, 21.0, 200)

            if run_kind == "target":
                if qual == targets["route"]:
                    cpu, wall, alloc = (7.0, 34.0, 4.0)
                elif qual == targets["search"]:
                    cpu, wall, alloc = (18.0, 52.0, 8.0)
                elif qual == targets["rerank"]:
                    cpu, wall, alloc = (41.2, 73.1, 12.4)
                elif qual == targets["score"]:
                    cpu, wall, alloc = (25.8, 44.0, 4.5)
                elif qual == targets["build_embedding"]:
                    cpu, wall, alloc = (9.4, 18.0, 64.0)
                elif qual == targets["append_cache"]:
                    cpu, wall, alloc = (5.2, 16.2, 58.0)

            hot = compute_hot_score(
                cpu_pct=cpu,
                wall_ms=wall,
                alloc_mb=alloc,
                invocations=invocations,
                regression_delta_pct=(18 if run_kind == "target" and qual in {targets["rerank"], targets["route"], targets["build_embedding"]} else 0),
            )
            metrics.append(
                {
                    "symbol_id": s["symbol_id"],
                    "cpu_pct": cpu,
                    "wall_ms": wall,
                    "alloc_mb": alloc,
                    "invocations": invocations,
                    "hot_score": hot,
                }
            )
        return metrics

    def make_line_metrics(run_kind: str) -> list[dict[str, Any]]:
        path = "app/services.py"
        cache_path = "app/cache.py"
        if run_kind == "base":
            return [
                {"file_path": path, "line_no": 41, "cpu_pct": 12.0, "wall_ms": 3.2, "alloc_mb": 1.0, "leak_score": 0.05},
                {"file_path": path, "line_no": 53, "cpu_pct": 15.0, "wall_ms": 5.5, "alloc_mb": 8.0, "leak_score": 0.10},
                {"file_path": path, "line_no": 64, "cpu_pct": 8.0, "wall_ms": 2.9, "alloc_mb": 12.0, "leak_score": 0.20},
                {"file_path": cache_path, "line_no": 16, "cpu_pct": 1.2, "wall_ms": 1.4, "alloc_mb": 17.0, "leak_score": 0.50},
            ]
        return [
            {"file_path": path, "line_no": 41, "cpu_pct": 18.3, "wall_ms": 4.8, "alloc_mb": 2.0, "leak_score": 0.10},
            {"file_path": path, "line_no": 53, "cpu_pct": 23.7, "wall_ms": 9.7, "alloc_mb": 64.0, "leak_score": 0.24},
            {"file_path": path, "line_no": 64, "cpu_pct": 10.8, "wall_ms": 4.0, "alloc_mb": 42.0, "leak_score": 0.15},
            {"file_path": cache_path, "line_no": 16, "cpu_pct": 2.6, "wall_ms": 2.1, "alloc_mb": 58.0, "leak_score": 0.87},
        ]

    def make_profile_samples(run_kind: str) -> list[dict[str, Any]]:
        base = [
            {
                "profile_kind": "cpu",
                "stack": ["request:/v1/search", "search_endpoint", "search", "rerank_candidates", "score_candidate"],
                "value": 120 if run_kind == "base" else 180,
                "unit": "samples",
                "route": "/v1/search",
            },
            {
                "profile_kind": "cpu",
                "stack": ["request:/v1/search", "search_endpoint", "search", "build_embedding_batch"],
                "value": 55 if run_kind == "base" else 90,
                "unit": "samples",
                "route": "/v1/search",
            },
            {
                "profile_kind": "cpu",
                "stack": ["request:/v1/search", "search_endpoint", "append_embedding_cache"],
                "value": 25 if run_kind == "base" else 45,
                "unit": "samples",
                "route": "/v1/search",
            },
            {
                "profile_kind": "wall",
                "stack": ["request:/v1/search", "search_endpoint", "search", "rerank_candidates"],
                "value": 41 if run_kind == "base" else 73,
                "unit": "ms",
                "route": "/v1/search",
            },
            {
                "profile_kind": "alloc",
                "stack": ["request:/v1/search", "search_endpoint", "build_embedding_batch"],
                "value": 28 if run_kind == "base" else 64,
                "unit": "mb",
                "route": "/v1/search",
            },
        ]
        return base

    def make_summary(run_kind: str) -> dict[str, Any]:
        if run_kind == "base":
            return {"cpu_total_pct": 78.4, "peak_alloc_mb": 72.0, "p95_ms": 146.0, "total_issues": 5}
        return {"cpu_total_pct": 96.8, "peak_alloc_mb": 168.0, "p95_ms": 188.0, "total_issues": 7}

    def make_issues(run_id: str, run_kind: str) -> list[dict[str, Any]]:
        issues = []
        items = [
            ("cpu_hotspot", "function", "app/services.py::rerank_candidates", 76.0 if run_kind == "base" else 91.2, {"cpu_pct": 29.0 if run_kind == "base" else 41.2}),
            ("request_regression", "route", "/v1/search", 64.0 if run_kind == "base" else 79.0, {"p95_ms": 146.0 if run_kind == "base" else 188.0}),
            ("alloc_spike", "function", "app/services.py::build_embedding_batch", 52.0 if run_kind == "base" else 84.0, {"alloc_mb": 28.0 if run_kind == "base" else 64.0}),
            ("leak_risk", "line", "app/cache.py:16", 55.0 if run_kind == "base" else 88.0, {"leak_score": 0.50 if run_kind == "base" else 0.87}),
            ("line_hotspot", "line", "app/services.py:53", 58.0 if run_kind == "base" else 82.0, {"alloc_mb": 8.0 if run_kind == "base" else 64.0}),
        ]
        for kind, target_type, target_ref, score, evidence in items:
            issues.append(
                {
                    "run_id": run_id,
                    "issue_kind": kind,
                    "target_type": target_type,
                    "target_ref": target_ref,
                    "score": score,
                    "severity": severity_from_score(score),
                    "summary": f"{target_ref}에서 {kind}가 관찰되었습니다.",
                    "evidence": evidence,
                }
            )
        if run_kind == "target":
            issues.append(
                {
                    "run_id": run_id,
                    "issue_kind": "cpu_hotspot",
                    "target_type": "function",
                    "target_ref": "app/services.py::search",
                    "score": 72.0,
                    "severity": severity_from_score(72.0),
                    "summary": "search orchestration cost increased",
                    "evidence": {"cpu_pct": 18.0},
                }
            )
            issues.append(
                {
                    "run_id": run_id,
                    "issue_kind": "alloc_spike",
                    "target_type": "function",
                    "target_ref": "app/cache.py::append_embedding_cache",
                    "score": 80.0,
                    "severity": severity_from_score(80.0),
                    "summary": "cache append path retains more memory than baseline",
                    "evidence": {"alloc_mb": 58.0},
                }
            )
        return issues

    created = []
    for run_id, run_kind, created_at in [
        ("demo_base", "base", datetime(2026, 4, 18, 10, 0, 0)),
        ("demo_target", "target", datetime(2026, 4, 18, 10, 30, 0)),
    ]:
        if store.exists(run_id) and not overwrite:
            continue
        symbol_metrics = make_metrics(run_kind)
        line_metrics = make_line_metrics(run_kind)
        profile_samples = make_profile_samples(run_kind)
        issues = make_issues(run_id, run_kind)
        route_metrics = build_route_metrics(profile_samples, issues, scenario="search_smoke", source_profiler="demo")
        summary = make_summary(run_kind)
        meta = {
            "run_id": run_id,
            "label": run_id,
            "created_at": created_at.isoformat(timespec="seconds"),
            "scenario": "search_smoke",
            "target": "uvicorn examples.fastapi_app.app.main:app",
            "git_sha": "abc1234" if run_kind == "base" else "def5678",
            "baseline_of": None,
            "tools_used": ["mock_pyspy", "mock_pyinstrument", "mock_scalene", "mock_memray"],
        }
        store.write_run(
            run_id,
            meta=meta,
            summary=summary,
            symbols=symbols,
            edges=edges,
            symbol_metrics=symbol_metrics,
            line_metrics=line_metrics,
            route_metrics=route_metrics,
            profile_samples=profile_samples,
            issues=issues,
        )
        demo_artifact = store.write_json(
            run_id,
            "artifacts/demo/profile_samples.json",
            {
                "run_id": run_id,
                "profiler": "mock_pyspy",
                "synthetic": True,
                "samples": profile_samples,
            },
        )
        normalized_files = store.list_existing_normalized_files(run_id)
        store.write_artifact_manifest(
            run_id,
            {
                "manifest_version": 1,
                "profiler": "demo",
                "raw_artifact_path": str(demo_artifact),
                "source_artifact_path": None,
                "raw_metadata": {
                    "synthetic": True,
                    "profile_sample_count": len(profile_samples),
                    "route_metric_count": len(route_metrics),
                },
                "artifacts": [
                    {
                        "path": str(demo_artifact),
                        "kind": "raw",
                        "profiler": "mock_pyspy",
                        "role": "profile_samples",
                        "content_type": "application/json",
                        "size_bytes": demo_artifact.stat().st_size,
                    },
                    *[
                        {
                            "path": path,
                            "kind": "normalized",
                            "profiler": "demo",
                            "role": Path(path).stem,
                            "content_type": "application/json",
                            "size_bytes": None,
                        }
                        for path in normalized_files
                    ],
                ],
                "generated_at": created_at.isoformat(timespec="seconds"),
                "normalized_files": normalized_files,
            },
        )
        created.append(run_id)
    return created
