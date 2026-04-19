from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.app.adapters.base import AdapterPlan, NormalizedProfile, make_symbol, safe_float, safe_int


class PyroscopeAdapter:
    name = "pyroscope"
    supports_attach = False
    supports_ingest = True
    backend_kind = "remote_profile_store"
    optional = True

    def build_plan(self, *, output_dir: Path, **_: Any) -> AdapterPlan:
        output = output_dir / "pyroscope" / "notes.txt"
        return AdapterPlan(
            name=self.name,
            command=["echo", "pyroscope is ingest-only in this MVP"],
            output_path=output,
            notes="Optional remote profile store backend. Use ingest artifacts, not live attach.",
        )

    def parse(self, artifact_path: Path, *, run_id: str) -> NormalizedProfile:
        with artifact_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)

        envelope = self._envelope(payload)
        raw_metadata = self._raw_metadata(payload, envelope)
        series = self._series(payload, envelope)
        if not series:
            raise ValueError(
                "unsupported pyroscope artifact format: expected a JSON envelope with a non-empty series array"
            )

        samples: list[dict[str, Any]] = []
        aggregate: dict[str, dict[str, Any]] = {}
        cpu_total = 0.0
        wall_total = 0.0
        alloc_total = 0.0

        for item in series:
            if not isinstance(item, dict):
                continue
            stack = self._stack(item)
            if not stack:
                continue

            value = safe_float(item.get("value") or item.get("samples") or item.get("count"), 0.0)
            if value <= 0:
                continue

            profile_kind = self._profile_kind(item, raw_metadata)
            unit = self._sample_unit(item, profile_kind)
            labels = self._labels(item, envelope)
            route = self._route_from_labels(labels)
            leaf = stack[-1]
            qualname = f"{leaf['file_path']}::{leaf['name']}:{leaf['line_no']}"

            samples.append(
                {
                    "profile_kind": profile_kind,
                    "stack": [frame["name"] for frame in stack],
                    "value": value,
                    "unit": unit,
                    "route": route,
                }
            )

            current = aggregate.setdefault(
                qualname,
                {
                    "name": leaf["name"],
                    "file_path": leaf["file_path"],
                    "line_no": leaf["line_no"],
                    "cpu_value": 0.0,
                    "wall_ms": 0.0,
                    "alloc_mb": 0.0,
                    "invocations": 0,
                },
            )
            current["invocations"] += 1

            if profile_kind == "cpu":
                current["cpu_value"] += value
                cpu_total += value
            elif profile_kind == "alloc":
                current["alloc_mb"] += value
                alloc_total += value
            else:
                current["wall_ms"] += value
                wall_total += value

        if not samples:
            raise ValueError("unsupported pyroscope artifact format: no parseable samples were found")

        total_cpu = cpu_total or 1.0
        total_wall = wall_total or 1.0
        total_alloc = alloc_total or 1.0

        symbols: list[dict[str, Any]] = []
        symbol_metrics: list[dict[str, Any]] = []
        for qualname, metric in sorted(
            aggregate.items(),
            key=lambda item: (
                item[1]["cpu_value"],
                item[1]["wall_ms"],
                item[1]["alloc_mb"],
                item[1]["invocations"],
            ),
            reverse=True,
        ):
            symbol = make_symbol(
                profiler=self.name,
                name=metric["name"],
                qualname=qualname,
                file_path=metric["file_path"],
                line_no=metric["line_no"],
                tags=[self.name, "remote"],
            )
            cpu_pct = round(metric["cpu_value"] / total_cpu * 100.0, 2) if cpu_total else 0.0
            wall_ms = round(metric["wall_ms"], 4)
            alloc_mb = round(metric["alloc_mb"], 4)
            hot_score = round(
                max(
                    cpu_pct,
                    (wall_ms / total_wall * 100.0) if wall_total else 0.0,
                    (alloc_mb / total_alloc * 100.0) if alloc_total else 0.0,
                ),
                2,
            )
            symbols.append(symbol)
            symbol_metrics.append(
                {
                    "symbol_id": symbol["symbol_id"],
                    "cpu_pct": cpu_pct,
                    "wall_ms": wall_ms,
                    "alloc_mb": alloc_mb,
                    "invocations": metric["invocations"],
                    "hot_score": hot_score,
                }
            )

        return NormalizedProfile(
            profiler_name=self.name,
            summary={
                "cpu_total_pct": round(sum(metric["cpu_pct"] for metric in symbol_metrics), 2),
                "peak_alloc_mb": round(max((metric["alloc_mb"] for metric in symbol_metrics), default=0.0), 4),
                "p95_ms": round(max((metric["wall_ms"] for metric in symbol_metrics), default=0.0), 4),
                "total_issues": 0,
            },
            symbols=symbols,
            edges=[],
            symbol_metrics=symbol_metrics,
            line_metrics=[],
            profile_samples=samples,
            issues=[],
            raw_metadata=raw_metadata,
        )

    def _envelope(self, payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            return payload["data"]
        if isinstance(payload, dict):
            return payload
        raise ValueError("unsupported pyroscope artifact format: expected a JSON object")

    def _raw_metadata(self, payload: dict[str, Any], envelope: dict[str, Any]) -> dict[str, Any]:
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        if not isinstance(metadata, dict):
            metadata = {}
        nested_metadata = envelope.get("metadata") if isinstance(envelope.get("metadata"), dict) else {}
        if isinstance(nested_metadata, dict):
            metadata = {**metadata, **nested_metadata}

        result: dict[str, Any] = {}
        field_map = {
            "backend": ("backend",),
            "app_name": ("app_name", "service_name", "__service_name__"),
            "query": ("query",),
            "from": ("from", "start"),
            "until": ("until", "to", "end"),
            "profile_type": ("profile_type", "__profile_type__", "profileType"),
        }
        for canonical, keys in field_map.items():
            value = self._first_present(envelope, keys)
            if value is None:
                value = self._first_present(metadata, keys)
            if value is not None:
                result[canonical] = value
        return result

    def _series(self, payload: dict[str, Any], envelope: dict[str, Any]) -> list[dict[str, Any]]:
        for source in (payload, envelope):
            for key in ("series", "samples", "data", "profiles"):
                value = source.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    def _stack(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        stack = item.get("stack") or item.get("frames") or item.get("locations")
        if isinstance(stack, dict):
            stack = [stack]
        if not isinstance(stack, list):
            return []

        frames: list[dict[str, Any]] = []
        for frame in stack:
            if isinstance(frame, str):
                frames.append({"name": frame, "file_path": "<unknown>", "line_no": 1})
            elif isinstance(frame, dict):
                frames.append(
                    {
                        "name": str(frame.get("name") or frame.get("function") or frame.get("symbol") or "<unknown>"),
                        "file_path": str(frame.get("file_path") or frame.get("file") or frame.get("filename") or "<unknown>"),
                        "line_no": safe_int(frame.get("line_no") or frame.get("line") or frame.get("lineno"), 1),
                    }
                )
        return frames

    def _labels(self, item: dict[str, Any], envelope: dict[str, Any]) -> dict[str, Any]:
        labels = item.get("labels")
        if isinstance(labels, dict):
            return labels
        labels = envelope.get("labels")
        if isinstance(labels, dict):
            return labels
        return {}

    def _route_from_labels(self, labels: dict[str, Any]) -> str | None:
        for key in ("route", "path", "http_route", "http.route", "route_path"):
            value = labels.get(key)
            if value:
                return str(value)
        return None

    def _profile_kind(self, item: dict[str, Any], raw_metadata: dict[str, Any]) -> str:
        explicit = str(item.get("profile_kind") or item.get("kind") or raw_metadata.get("profile_type") or "").lower()
        if "cpu" in explicit:
            return "cpu"
        if any(token in explicit for token in ("alloc", "memory", "mem", "inuse", "heap")):
            return "alloc"
        if "wall" in explicit or "time" in explicit or "duration" in explicit:
            return "wall"
        return "wall"

    def _sample_unit(self, item: dict[str, Any], profile_kind: str) -> str:
        unit = item.get("unit")
        if isinstance(unit, str) and unit.strip():
            return unit
        if profile_kind == "cpu":
            return "samples"
        if profile_kind == "alloc":
            return "mb"
        return "ms"

    def _first_present(self, payload: dict[str, Any], keys: tuple[str, ...]) -> Any:
        for key in keys:
            if key in payload and payload[key] is not None:
                return payload[key]
        return None
