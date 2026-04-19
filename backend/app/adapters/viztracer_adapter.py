from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, issue_for_metric, make_symbol, safe_float, safe_int


class VizTracerAdapter:
    name = "viztracer"
    supports_attach = True

    def build_plan(
        self,
        *,
        output_dir: Path,
        target: list[str] | None = None,
        pid: int | None = None,
        duration_seconds: int | None = None,
    ) -> AdapterPlan:
        output = output_dir / "artifacts" / "viztracer" / "trace.json"
        if pid is not None:
            command = ["viztracer", "--attach", str(pid), "-o", str(output)]
            if duration_seconds:
                command.extend(["-t", str(duration_seconds)])
        else:
            command = ["viztracer", "-o", str(output), *(target or ["python", "your_script.py"])]
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="async 타임라인/실행 흐름 분석용.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        events = payload.get("traceEvents") if isinstance(payload, dict) else payload
        if not isinstance(events, list):
            events = []

        samples: list[dict[str, Any]] = []
        metric_by_name: dict[str, dict[str, Any]] = {}
        line_metrics_by_key: dict[tuple[str, int], dict[str, Any]] = {}

        for event in events:
            if not isinstance(event, dict) or event.get("ph") != "X":
                continue
            name = str(event.get("name") or "<unknown>")
            if name.startswith("process_") or name.startswith("thread_"):
                continue
            args = event.get("args") if isinstance(event.get("args"), dict) else {}
            file_path = str(args.get("file") or args.get("file_path") or args.get("filename") or event.get("cat") or "<unknown>")
            line_no = safe_int(args.get("line") or args.get("line_no") or args.get("lineno"), 1)
            wall_ms = round(safe_float(event.get("dur")) / 1000, 4)
            if wall_ms <= 0:
                continue
            qualname = f"{file_path}::{name}:{line_no}"
            stack = args.get("stack") if isinstance(args.get("stack"), list) else [name]
            samples.append({"profile_kind": "wall", "stack": [str(x) for x in stack], "value": wall_ms, "unit": "ms", "route": args.get("route")})
            current = metric_by_name.setdefault(qualname, {"name": name, "file_path": file_path, "line_no": line_no, "wall_ms": 0.0, "invocations": 0})
            current["wall_ms"] += wall_ms
            current["invocations"] += 1
            if file_path != "<unknown>":
                key = (file_path, line_no)
                line = line_metrics_by_key.setdefault(key, {"file_path": file_path, "line_no": line_no, "cpu_pct": 0.0, "wall_ms": 0.0, "alloc_mb": 0.0, "leak_score": 0.0})
                line["wall_ms"] += wall_ms

        total_wall = sum(v["wall_ms"] for v in metric_by_name.values()) or 1.0
        symbols = []
        symbol_metrics = []
        issues = []
        for qualname, metric in sorted(metric_by_name.items(), key=lambda item: item[1]["wall_ms"], reverse=True):
            symbol = make_symbol(
                profiler=self.name,
                name=metric["name"],
                qualname=qualname,
                file_path=metric["file_path"],
                line_no=metric["line_no"],
                tags=[self.name, "timeline"],
            )
            wall_ms = round(metric["wall_ms"], 4)
            hot_score = round(min(100.0, wall_ms / total_wall * 100), 2)
            symbols.append(symbol)
            symbol_metrics.append({"symbol_id": symbol["symbol_id"], "cpu_pct": 0.0, "wall_ms": wall_ms, "alloc_mb": 0.0, "invocations": metric["invocations"], "hot_score": hot_score})
            if hot_score >= 35:
                issues.append(
                    issue_for_metric(
                        run_id=run_id,
                        issue_kind="timeline_hotspot",
                        target_type="function",
                        target_ref=qualname,
                        score=hot_score,
                        summary=f"{metric['name']} dominates VizTracer duration events.",
                        evidence={"wall_ms": wall_ms, "artifact": str(artifact_path)},
                    )
                )

        return NormalizedProfile(
            profiler_name=self.name,
            summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 0.0, "p95_ms": max((m["wall_ms"] for m in symbol_metrics), default=0.0), "total_issues": len(issues)},
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=[{**v, "wall_ms": round(v["wall_ms"], 4)} for v in line_metrics_by_key.values()],
            profile_samples=samples,
            issues=issues,
            raw_metadata={"artifact_path": str(artifact_path), "event_count": len(events)},
        )
