from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, issue_for_metric, make_symbol, safe_float, safe_int


class PyInstrumentAdapter:
    name = "pyinstrument"
    supports_attach = False

    def build_plan(self, *, output_dir: Path, target: list[str] | None = None) -> AdapterPlan:
        output = output_dir / "artifacts" / "pyinstrument" / "profile.json"
        command = ["pyinstrument", "--renderer", "json", "-o", str(output)]
        command.extend(target or ["python", "your_script.py"])
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="요청 단위 wall-clock 분석. 실제 연동 시 FastAPI middleware 또는 scenario runner와 연결.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        root = (
            payload.get("root_frame")
            or payload.get("root")
            or payload.get("frame")
            or payload.get("session", {}).get("root_frame")
            or payload
        )
        samples: list[dict[str, Any]] = []
        metric_by_frame: dict[str, dict[str, Any]] = {}

        def duration_ms(frame: dict[str, Any]) -> float:
            for key in ("time", "total_time", "self_time", "duration"):
                if key in frame:
                    return round(safe_float(frame.get(key)) * 1000, 4)
            return 0.0

        def frame_name(frame: dict[str, Any]) -> str:
            return str(frame.get("function") or frame.get("name") or frame.get("identifier") or "<unknown>")

        def walk(frame: dict[str, Any], stack: list[str]) -> None:
            name = frame_name(frame)
            file_path = str(frame.get("file_path") or frame.get("file") or frame.get("filename") or "<unknown>")
            line_no = safe_int(frame.get("line_no") or frame.get("line") or frame.get("lineno"), 1)
            wall_ms = duration_ms(frame)
            qualname = f"{file_path}::{name}:{line_no}"
            next_stack = [*stack, name]
            if wall_ms > 0:
                samples.append({"profile_kind": "wall", "stack": next_stack, "value": wall_ms, "unit": "ms", "route": payload.get("route")})
                current = metric_by_frame.setdefault(
                    qualname,
                    {"name": name, "file_path": file_path, "line_no": line_no, "wall_ms": 0.0, "invocations": 0},
                )
                current["wall_ms"] += wall_ms
                current["invocations"] += 1
            for child in frame.get("children") or []:
                if isinstance(child, dict):
                    walk(child, next_stack)

        if isinstance(root, dict):
            walk(root, [])

        total_wall = sum(v["wall_ms"] for v in metric_by_frame.values()) or 1.0
        symbols = []
        symbol_metrics = []
        issues = []
        for qualname, metric in sorted(metric_by_frame.items(), key=lambda item: item[1]["wall_ms"], reverse=True):
            symbol = make_symbol(
                profiler=self.name,
                name=metric["name"],
                qualname=qualname,
                file_path=metric["file_path"],
                line_no=metric["line_no"],
                tags=[self.name, "wall"],
            )
            wall_ms = round(metric["wall_ms"], 4)
            hot_score = round(min(100.0, wall_ms / total_wall * 100), 2)
            symbols.append(symbol)
            symbol_metrics.append(
                {
                    "symbol_id": symbol["symbol_id"],
                    "cpu_pct": 0.0,
                    "wall_ms": wall_ms,
                    "alloc_mb": 0.0,
                    "invocations": metric["invocations"],
                    "hot_score": hot_score,
                }
            )
            if hot_score >= 25:
                issues.append(
                    issue_for_metric(
                        run_id=run_id,
                        issue_kind="wall_hotspot",
                        target_type="function",
                        target_ref=qualname,
                        score=hot_score,
                        summary=f"{metric['name']} accounts for {hot_score:.1f}% of pyinstrument wall time.",
                        evidence={"wall_ms": wall_ms, "artifact": str(artifact_path)},
                    )
                )

        p95_ms = max((m["wall_ms"] for m in symbol_metrics), default=0.0)
        return NormalizedProfile(
            profiler_name=self.name,
            summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 0.0, "p95_ms": p95_ms, "total_issues": len(issues)},
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=[],
            profile_samples=samples,
            issues=issues,
            raw_metadata={"artifact_path": str(artifact_path), "duration": payload.get("duration")},
        )
