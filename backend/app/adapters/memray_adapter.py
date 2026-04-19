from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, issue_for_metric, make_symbol, mb_from_bytes_or_mb, safe_float, safe_int


class MemrayAdapter:
    name = "memray"
    supports_attach = False

    def build_plan(self, *, output_dir: Path, target: list[str] | None = None) -> AdapterPlan:
        output = output_dir / "artifacts" / "memray" / "memray.bin"
        command = ["memray", "run", "-o", str(output), *(target or ["your_script.py"])]
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="allocation / peak memory 분석용. 정규화에는 `memray stats --json -o memray.stats.json memray.bin` 출력 사용 권장.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        if artifact_path.suffix == ".bin":
            raise ValueError("Memray binary captures must first be exported with `memray stats --json`.")
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        records = self._allocation_records(payload)
        samples = []
        aggregate: dict[str, dict[str, Any]] = {}
        line_metrics: dict[tuple[str, int], dict[str, Any]] = {}

        for record in records:
            size_mb = self._record_size_mb(record)
            stack = self._record_stack(record)
            if not stack or size_mb <= 0:
                continue
            leaf = stack[-1]
            qualname = f"{leaf['file_path']}::{leaf['name']}:{leaf['line_no']}"
            samples.append({"profile_kind": "alloc", "stack": [frame["name"] for frame in stack], "value": size_mb, "unit": "mb", "route": None})
            current = aggregate.setdefault(qualname, {"name": leaf["name"], "file_path": leaf["file_path"], "line_no": leaf["line_no"], "alloc_mb": 0.0, "invocations": 0})
            current["alloc_mb"] += size_mb
            current["invocations"] += safe_int(record.get("count") or record.get("num_allocations") or record.get("n_allocations"), 1)
            key = (leaf["file_path"], leaf["line_no"])
            line = line_metrics.setdefault(key, {"file_path": leaf["file_path"], "line_no": leaf["line_no"], "cpu_pct": 0.0, "wall_ms": 0.0, "alloc_mb": 0.0, "leak_score": 0.0})
            line["alloc_mb"] += size_mb

        peak_alloc_mb = self._peak_alloc_mb(payload, aggregate)
        symbols = []
        symbol_metrics = []
        issues = []
        for qualname, metric in sorted(aggregate.items(), key=lambda item: item[1]["alloc_mb"], reverse=True):
            symbol = make_symbol(
                profiler=self.name,
                name=metric["name"],
                qualname=qualname,
                file_path=metric["file_path"],
                line_no=metric["line_no"],
                tags=[self.name, "alloc"],
            )
            alloc_mb = round(metric["alloc_mb"], 4)
            hot_score = round(min(100.0, alloc_mb / max(peak_alloc_mb, 1.0) * 100), 2)
            symbols.append(symbol)
            symbol_metrics.append({"symbol_id": symbol["symbol_id"], "cpu_pct": 0.0, "wall_ms": 0.0, "alloc_mb": alloc_mb, "invocations": metric["invocations"], "hot_score": hot_score})
            if hot_score >= 35:
                issues.append(
                    issue_for_metric(
                        run_id=run_id,
                        issue_kind="alloc_hotspot",
                        target_type="function",
                        target_ref=qualname,
                        score=hot_score,
                        summary=f"{metric['name']} is a top Memray allocation site.",
                        evidence={"alloc_mb": alloc_mb, "peak_alloc_mb": peak_alloc_mb, "artifact": str(artifact_path)},
                    )
                )

        normalized_lines = []
        for metric in line_metrics.values():
            metric["alloc_mb"] = round(metric["alloc_mb"], 4)
            metric["leak_score"] = round(min(1.0, metric["alloc_mb"] / max(peak_alloc_mb, 1.0)), 4)
            normalized_lines.append(metric)

        return NormalizedProfile(
            profiler_name=self.name,
            summary={"cpu_total_pct": 0.0, "peak_alloc_mb": peak_alloc_mb, "p95_ms": 0.0, "total_issues": len(issues)},
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=normalized_lines,
            profile_samples=samples,
            issues=issues,
            raw_metadata={"artifact_path": str(artifact_path), "record_count": len(records)},
        )

    def _allocation_records(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        keys = (
            "high_water_mark_by_location",
            "high_watermark_by_location",
            "largest_allocations_by_size",
            "largest_allocating_locations_by_size",
            "allocations",
            "records",
        )
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return []

    def _record_size_mb(self, record: dict[str, Any]) -> float:
        for key in ("size", "total_size", "bytes", "total_bytes", "allocated", "allocation_size"):
            if key in record:
                return mb_from_bytes_or_mb(record[key])
        return 0.0

    def _record_stack(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        stack = record.get("stack") or record.get("stack_trace") or record.get("location") or record.get("locations")
        if isinstance(stack, dict):
            stack = [stack]
        if not isinstance(stack, list):
            stack = [record]

        frames = []
        for frame in stack:
            if isinstance(frame, str):
                frames.append({"name": frame, "file_path": "<unknown>", "line_no": 1})
            elif isinstance(frame, dict):
                frames.append(
                    {
                        "name": str(frame.get("function") or frame.get("name") or frame.get("symbol") or "<unknown>"),
                        "file_path": str(frame.get("file") or frame.get("filename") or frame.get("file_path") or "<unknown>"),
                        "line_no": safe_int(frame.get("line") or frame.get("lineno") or frame.get("line_no"), 1),
                    }
                )
        return frames

    def _peak_alloc_mb(self, payload: dict[str, Any], aggregate: dict[str, dict[str, Any]]) -> float:
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        for source in (payload, metadata):
            for key in ("peak_alloc_mb", "peak_memory_mb", "peak_memory", "high_watermark", "total_memory_allocated"):
                if key in source:
                    return mb_from_bytes_or_mb(source[key])
        return round(sum(item["alloc_mb"] for item in aggregate.values()), 4)
