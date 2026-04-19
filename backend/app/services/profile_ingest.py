from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.app.adapters.registry import get_adapter
from backend.app.services.route_metrics import build_route_metrics
from backend.app.storage.run_store import RunStore


class ProfileIngestService:
    def __init__(self, store: RunStore | None = None) -> None:
        self.store = store or RunStore()

    def ingest(
        self,
        *,
        profiler: str,
        artifact_path: str | Path,
        run_id: str | None = None,
        label: str | None = None,
        scenario: str | None = None,
        target: str | None = None,
        route: str | None = None,
        method: str | None = None,
        additional_artifacts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        adapter = get_adapter(profiler)
        source = Path(artifact_path).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(f"artifact not found: {source}")

        run_id = run_id or f"{adapter.name.replace('-', '_')}_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        artifact = self._preserve_artifact(run_id=run_id, profiler=adapter.name, source=source)
        normalized = adapter.parse(artifact, run_id=run_id)

        meta = {
            "run_id": run_id,
            "label": label or run_id,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scenario": scenario or f"{adapter.name}_ingest",
            "target": target,
            "git_sha": None,
            "baseline_of": None,
            "tools_used": [adapter.name],
        }
        _apply_sample_context(normalized.profile_samples, route=route, method=method)
        route_metrics = build_route_metrics(
            normalized.profile_samples,
            normalized.issues,
            scenario=meta["scenario"],
            source_profiler=adapter.name,
        )
        self.store.write_run(
            run_id,
            meta=meta,
            summary=normalized.summary,
            symbols=normalized.symbols,
            edges=normalized.edges,
            symbol_metrics=normalized.symbol_metrics,
            line_metrics=normalized.line_metrics,
            route_metrics=route_metrics,
            profile_samples=normalized.profile_samples,
            issues=normalized.issues,
        )
        normalized_files = self.store.list_existing_normalized_files(run_id)
        artifact_entries = [
            {
                "path": str(artifact),
                "kind": "raw",
                "profiler": adapter.name,
                "role": "profile_input",
                "content_type": _content_type_for(artifact),
                "size_bytes": artifact.stat().st_size if artifact.exists() else None,
            },
            *[
                {
                    "path": path,
                    "kind": "normalized",
                    "profiler": adapter.name,
                    "role": Path(path).stem,
                    "content_type": "application/json",
                    "size_bytes": None,
                }
                for path in normalized_files
            ],
        ]
        if additional_artifacts:
            artifact_entries.extend(additional_artifacts)
        self.store.write_artifact_manifest(
            run_id,
            {
                "manifest_version": 1,
                "profiler": adapter.name,
                "raw_artifact_path": str(artifact),
                "source_artifact_path": str(source),
                "raw_metadata": normalized.raw_metadata,
                "artifacts": _dedupe_artifact_entries(artifact_entries),
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "normalized_files": normalized_files,
            },
        )
        return {
            "run_id": run_id,
            "status": "created",
            "profiler": adapter.name,
            "artifact_path": str(artifact),
            "symbol_count": len(normalized.symbols),
            "line_metric_count": len(normalized.line_metrics),
            "sample_count": len(normalized.profile_samples),
            "issue_count": len(normalized.issues),
        }

    def _preserve_artifact(self, *, run_id: str, profiler: str, source: Path) -> Path:
        artifact_dir = profiler.replace("-", "")
        target = self.store.run_dir(run_id) / "artifacts" / artifact_dir / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source != target.resolve():
            shutil.copy2(source, target)
        return target


def _content_type_for(path: Path) -> str:
    if path.suffix.lower() == ".json":
        return "application/json"
    return "application/octet-stream"


def _apply_sample_context(
    profile_samples: list[dict[str, Any]],
    *,
    route: str | None = None,
    method: str | None = None,
) -> None:
    context = {"route": route, "method": method}
    context = {key: value for key, value in context.items() if value is not None}
    if not context:
        return

    for sample in profile_samples:
        for key, value in context.items():
            if sample.get(key) is None:
                sample[key] = value


def _dedupe_artifact_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for entry in entries:
        path = entry.get("path")
        if not isinstance(path, str) or not path:
            continue
        deduped[path] = entry
    return list(deduped.values())
