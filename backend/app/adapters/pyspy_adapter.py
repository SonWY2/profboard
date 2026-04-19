from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, issue_for_metric, make_symbol, safe_float


class PySpyAdapter:
    name = "py-spy"
    supports_attach = True

    def build_plan(self, *, pid: int, output_dir: Path, duration_seconds: int | None = None) -> AdapterPlan:
        output = output_dir / "artifacts" / "pyspy" / "profile.speedscope.json"
        command = ["py-spy", "record", "--pid", str(pid), "--format", "speedscope"]
        if duration_seconds:
            command.extend(["--duration", str(duration_seconds)])
        command.extend(["-o", str(output)])
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="CPU attach profile. 결과는 speedscope JSON으로 저장하는 것을 권장.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        shared_frames = payload.get("shared", {}).get("frames", [])
        samples: list[dict[str, Any]] = []
        leaf_values: dict[str, float] = {}
        frame_info: dict[str, dict[str, Any]] = {}

        for profile in payload.get("profiles", []):
            frames = profile.get("frames") or shared_frames
            stacks = profile.get("samples") or []
            weights = profile.get("weights") or [1 for _ in stacks]
            unit = profile.get("unit") or profile.get("weightUnit") or "samples"
            for stack_ids, weight in zip(stacks, weights):
                stack = []
                leaf_qualname = None
                for frame_id in stack_ids:
                    if not isinstance(frame_id, int) or frame_id < 0 or frame_id >= len(frames):
                        continue
                    frame = frames[frame_id]
                    name = str(frame.get("name") or frame.get("function") or "<unknown>")
                    file_path = str(frame.get("file") or frame.get("file_path") or "<unknown>")
                    line_no = frame.get("line") or frame.get("line_no") or 1
                    qualname = f"{file_path}::{name}:{line_no}"
                    frame_info[qualname] = {"name": name, "file_path": file_path, "line_no": line_no}
                    leaf_qualname = qualname
                    stack.append(name)
                if not stack:
                    continue
                value = safe_float(weight, 1.0)
                leaf = leaf_qualname or stack[-1]
                leaf_values[leaf] = leaf_values.get(leaf, 0.0) + value
                samples.append({"profile_kind": "cpu", "stack": stack, "value": value, "unit": unit, "route": None})

        total = sum(leaf_values.values()) or 1.0
        symbols = []
        symbol_metrics = []
        issues = []
        for qualname, value in sorted(leaf_values.items(), key=lambda item: item[1], reverse=True):
            info = frame_info.get(qualname, {"name": qualname, "file_path": "<unknown>", "line_no": 1})
            symbol = make_symbol(
                profiler=self.name,
                name=info["name"],
                qualname=qualname,
                file_path=info["file_path"],
                line_no=info["line_no"],
                tags=[self.name, "cpu"],
            )
            cpu_pct = round(value / total * 100, 2)
            hot_score = cpu_pct
            symbols.append(symbol)
            symbol_metrics.append(
                {
                    "symbol_id": symbol["symbol_id"],
                    "cpu_pct": cpu_pct,
                    "wall_ms": 0.0,
                    "alloc_mb": 0.0,
                    "invocations": int(value),
                    "hot_score": hot_score,
                }
            )
            if cpu_pct >= 25:
                issues.append(
                    issue_for_metric(
                        run_id=run_id,
                        issue_kind="cpu_hotspot",
                        target_type="function",
                        target_ref=qualname,
                        score=hot_score,
                        summary=f"{info['name']} accounts for {cpu_pct:.1f}% of py-spy samples.",
                        evidence={"cpu_pct": cpu_pct, "samples": value, "artifact": str(artifact_path)},
                    )
                )

        return NormalizedProfile(
            profiler_name=self.name,
            summary={"cpu_total_pct": round(sum(m["cpu_pct"] for m in symbol_metrics), 2), "peak_alloc_mb": 0.0, "p95_ms": 0.0, "total_issues": len(issues)},
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=[],
            profile_samples=samples,
            issues=issues,
            raw_metadata={"artifact_path": str(artifact_path), "profile_count": len(payload.get("profiles", []))},
        )
