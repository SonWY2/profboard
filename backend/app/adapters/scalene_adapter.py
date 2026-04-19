from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, issue_for_metric, make_symbol, safe_float, safe_int


class ScaleneAdapter:
    name = "scalene"
    supports_attach = False

    def build_plan(self, *, output_dir: Path, target: list[str] | None = None) -> AdapterPlan:
        output = output_dir / "artifacts" / "scalene" / "scalene.json"
        command = ["scalene", "run", "-o", str(output), *(target or ["your_script.py"])]
        return AdapterPlan(
            name=self.name,
            command=command,
            output_path=output,
            notes="line-level CPU/memory/leak 분석용.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        line_metrics = []
        for file_path, line_no, record in self._iter_line_records(payload):
            cpu_breakdown = self._extract_cpu_breakdown(record)
            cpu_pct = cpu_breakdown["cpu_pct"]
            alloc_mb = self._extract_alloc_mb(record)
            leak_score = self._extract_leak_score(record)
            wall_ms = self._extract_wall_ms(record)
            copy_mb_per_s = self._extract_copy_mb_per_s(record)
            if cpu_pct == 0 and alloc_mb == 0 and wall_ms == 0 and leak_score == 0 and copy_mb_per_s == 0:
                continue
            line_metrics.append(
                {
                    "file_path": file_path,
                    "line_no": line_no,
                    "cpu_pct": round(cpu_pct, 4),
                    "python_cpu_pct": round(cpu_breakdown["python_cpu_pct"], 4),
                    "native_cpu_pct": round(cpu_breakdown["native_cpu_pct"], 4),
                    "copy_mb_per_s": round(copy_mb_per_s, 4),
                    "wall_ms": round(wall_ms, 4),
                    "alloc_mb": round(alloc_mb, 4),
                    "leak_score": round(leak_score, 4),
                }
            )

        symbols = []
        symbol_metrics = []
        issues = []
        for metric in sorted(
            line_metrics,
            key=lambda row: (row["cpu_pct"], row["alloc_mb"], row["copy_mb_per_s"], row["leak_score"]),
            reverse=True,
        ):
            qualname = f"{metric['file_path']}:{metric['line_no']}"
            symbol = make_symbol(
                profiler=self.name,
                name=qualname,
                qualname=qualname,
                file_path=metric["file_path"],
                kind="function",
                line_no=metric["line_no"],
                tags=[self.name, "line"],
            )
            hot_score = round(min(100.0, metric["cpu_pct"] + metric["alloc_mb"] + metric["leak_score"] * 25), 2)
            symbols.append(symbol)
            symbol_metrics.append(
                {
                    "symbol_id": symbol["symbol_id"],
                    "cpu_pct": metric["cpu_pct"],
                    "wall_ms": metric["wall_ms"],
                    "alloc_mb": metric["alloc_mb"],
                    "invocations": 0,
                    "hot_score": hot_score,
                }
            )
            if hot_score >= 50:
                issues.append(
                    issue_for_metric(
                        run_id=run_id,
                        issue_kind="line_hotspot",
                        target_type="line",
                        target_ref=qualname,
                        score=hot_score,
                        summary=f"Scalene reports CPU or memory pressure at {qualname}.",
                        evidence={**metric, "artifact": str(artifact_path)},
                    )
                )

        return NormalizedProfile(
            profiler_name=self.name,
            summary={
                "cpu_total_pct": round(sum(row["cpu_pct"] for row in line_metrics), 2),
                "peak_alloc_mb": max((row["alloc_mb"] for row in line_metrics), default=0.0),
                "p95_ms": max((row["wall_ms"] for row in line_metrics), default=0.0),
                "total_issues": len(issues),
            },
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=line_metrics,
            profile_samples=[],
            issues=issues,
            raw_metadata={"artifact_path": str(artifact_path), "line_count": len(line_metrics)},
        )

    def _iter_line_records(self, payload: Any) -> Iterable[tuple[str, int, dict[str, Any]]]:
        if isinstance(payload, dict) and isinstance(payload.get("files"), dict):
            file_map = payload["files"]
        elif isinstance(payload, dict):
            file_map = {k: v for k, v in payload.items() if isinstance(v, (dict, list))}
        else:
            file_map = {}

        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    file_path = str(item.get("file") or item.get("file_path") or item.get("filename") or "<unknown>")
                    line_no = safe_int(item.get("line") or item.get("line_no") or item.get("lineno"), 1)
                    yield file_path, line_no, item

        for file_path, file_payload in file_map.items():
            if not isinstance(file_payload, dict):
                continue
            lines = file_payload.get("lines") or file_payload.get("line_metrics") or file_payload
            if isinstance(lines, dict):
                for line_key, record in lines.items():
                    if isinstance(record, dict) and str(line_key).isdigit():
                        yield str(file_path), safe_int(line_key, 1), record
            elif isinstance(lines, list):
                for record in lines:
                    if isinstance(record, dict):
                        line_no = safe_int(record.get("line") or record.get("line_no") or record.get("lineno"), 1)
                        yield str(file_path), line_no, record

    def _extract_cpu_breakdown(self, record: dict[str, Any]) -> dict[str, float]:
        python_cpu_pct = self._extract_first_value(
            record,
            ("n_cpu_percent_python", "python_cpu_pct", "python_cpu_percent", "python_percent_cpu"),
        ) or 0.0
        native_cpu_pct = self._extract_first_value(
            record,
            ("n_cpu_percent_c", "native_cpu_pct", "native_cpu_percent", "native_percent_cpu"),
        ) or 0.0
        explicit_total = self._extract_first_value(record, ("cpu_pct", "cpu_percent", "percent_cpu"))
        if explicit_total is not None:
            total = explicit_total
        else:
            total = python_cpu_pct + native_cpu_pct
            handled = {
                "n_cpu_percent_python",
                "python_cpu_pct",
                "python_cpu_percent",
                "python_percent_cpu",
                "n_cpu_percent_c",
                "native_cpu_pct",
                "native_cpu_percent",
                "native_percent_cpu",
                "cpu_pct",
                "cpu_percent",
                "percent_cpu",
            }
            for key, value in record.items():
                lower = key.lower()
                if key in handled:
                    continue
                if "cpu" in lower and ("pct" in lower or "percent" in lower):
                    total += safe_float(value)
        return {
            "cpu_pct": total,
            "python_cpu_pct": python_cpu_pct,
            "native_cpu_pct": native_cpu_pct,
        }

    def _extract_first_value(self, record: dict[str, Any], keys: tuple[str, ...]) -> float | None:
        for key in keys:
            if key in record:
                return safe_float(record[key])
        return None

    def _extract_copy_mb_per_s(self, record: dict[str, Any]) -> float:
        for key in ("copy_mb_per_s", "copy_mb_per_sec", "copy_mbps", "copy_mb_s", "copy_volume_mb_per_s", "copy_volume_mb_per_sec"):
            if key in record:
                return safe_float(record[key])
        for key, value in record.items():
            lower = key.lower()
            if "copy" in lower and ("mb" in lower or "mib" in lower or "sec" in lower or "per" in lower):
                return safe_float(value)
        return 0.0

    def _extract_alloc_mb(self, record: dict[str, Any]) -> float:
        for key in ("alloc_mb", "memory_mb", "n_malloc_mb", "malloc_mb", "net_memory_mb", "growth_mb"):
            if key in record:
                return safe_float(record[key])
        for key, value in record.items():
            lower = key.lower()
            if "memory" in lower or "alloc" in lower or "malloc" in lower:
                number = safe_float(value)
                if "byte" in lower:
                    number = number / (1024 * 1024)
                return number
        return 0.0

    def _extract_wall_ms(self, record: dict[str, Any]) -> float:
        for key in ("wall_ms", "time_ms", "elapsed_ms"):
            if key in record:
                return safe_float(record[key])
        for key in ("time", "elapsed", "wall_time"):
            if key in record:
                return safe_float(record[key]) * 1000
        return 0.0

    def _extract_leak_score(self, record: dict[str, Any]) -> float:
        for key in ("leak_score", "leak_velocity", "memory_growth_rate"):
            if key in record:
                return min(1.0, max(0.0, safe_float(record[key])))
        alloc = self._extract_alloc_mb(record)
        return min(1.0, alloc / 256) if alloc > 0 else 0.0
