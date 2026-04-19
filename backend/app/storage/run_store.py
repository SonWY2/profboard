from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from backend.app.config import RUNS_DIR


class RunStore:
    def __init__(self, runs_dir: Path | None = None) -> None:
        self.runs_dir = (runs_dir or RUNS_DIR).resolve()
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    def run_dir(self, run_id: str) -> Path:
        return self._safe_path(run_id)

    def exists(self, run_id: str) -> bool:
        try:
            return self.run_dir(run_id).exists()
        except ValueError:
            return False

    def list_run_ids(self) -> list[str]:
        run_ids: list[str] = []
        for path in self.runs_dir.iterdir():
            if not path.is_dir():
                continue
            try:
                self._safe_path(path.name)
            except ValueError:
                continue
            run_ids.append(path.name)
        return sorted(run_ids)

    def list_runs(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for run_id in self.list_run_ids():
            try:
                items.append(self.read_json(run_id, "meta.json"))
            except FileNotFoundError:
                continue
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def read_json(self, run_id: str, relative_path: str) -> Any:
        path = self._safe_path(run_id, relative_path)
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def read_json_optional(self, run_id: str, relative_path: str, default: Any) -> Any:
        try:
            return self.read_json(run_id, relative_path)
        except FileNotFoundError:
            return deepcopy(default)

    def read_normalized_list(self, run_id: str, filename: str) -> list[dict[str, Any]]:
        return self.read_json_optional(run_id, f"normalized/{filename}", [])

    def read_normalized_dict(self, run_id: str, filename: str) -> dict[str, Any]:
        return self.read_json_optional(run_id, f"normalized/{filename}", {})

    def read_issue_annotations(self, run_id: str) -> dict[str, Any]:
        annotations = self.read_json_optional(run_id, "normalized/issue_annotations.json", {})
        return annotations if isinstance(annotations, dict) else {}

    def list_existing_normalized_files(self, run_id: str) -> list[str]:
        normalized_dir = self.run_dir(run_id) / "normalized"
        if not normalized_dir.exists():
            return []
        return sorted([f"normalized/{path.name}" for path in normalized_dir.iterdir() if path.is_file()])

    def read_artifact_manifest(self, run_id: str) -> dict[str, Any]:
        manifest = self.read_json_optional(run_id, "artifacts/manifest.json", {})
        if not isinstance(manifest, dict):
            manifest = {}
        defaults = {
            "manifest_version": 1,
            "profiler": None,
            "raw_artifact_path": None,
            "source_artifact_path": None,
            "raw_metadata": {},
            "artifacts": [],
            "generated_at": None,
            "normalized_files": self.list_existing_normalized_files(run_id),
        }
        return {**defaults, **manifest}

    def write_artifact_manifest(self, run_id: str, manifest: dict[str, Any]) -> Path:
        current = self.read_json_optional(run_id, "artifacts/manifest.json", {})
        if not isinstance(current, dict):
            current = {}
        payload = {**current, **manifest}
        payload.setdefault("manifest_version", 1)
        payload.setdefault("raw_metadata", {})
        payload.setdefault("artifacts", [])
        payload.setdefault("normalized_files", self.list_existing_normalized_files(run_id))
        return self.write_json(run_id, "artifacts/manifest.json", payload)

    def write_json(self, run_id: str, relative_path: str, payload: Any) -> Path:
        path = self._safe_path(run_id, relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return path

    def write_text(self, run_id: str, relative_path: str, content: str) -> Path:
        path = self._safe_path(run_id, relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def write_run(
        self,
        run_id: str,
        *,
        meta: dict[str, Any],
        summary: dict[str, Any],
        symbols: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        symbol_metrics: list[dict[str, Any]],
        line_metrics: list[dict[str, Any]],
        profile_samples: list[dict[str, Any]],
        issues: list[dict[str, Any]],
        route_metrics: list[dict[str, Any]] | None = None,
    ) -> None:
        self.write_json(run_id, "meta.json", meta)
        self.write_json(run_id, "normalized/summary.json", summary)
        self.write_json(run_id, "normalized/symbols.json", symbols)
        self.write_json(run_id, "normalized/edges.json", edges)
        self.write_json(run_id, "normalized/symbol_metrics.json", symbol_metrics)
        self.write_json(run_id, "normalized/line_metrics.json", line_metrics)
        self.write_json(run_id, "normalized/route_metrics.json", route_metrics or [])
        self.write_json(run_id, "normalized/profile_samples.json", profile_samples)
        self.write_json(run_id, "normalized/issues.json", issues)

    def _safe_path(self, run_id: str, relative_path: str | None = None) -> Path:
        run_key = Path(run_id)
        if (
            not run_id
            or run_key.is_absolute()
            or len(run_key.parts) != 1
            or run_key.parts[0] in {".", ".."}
            or run_key.parts[0].startswith(".")
        ):
            raise ValueError(f"unsafe run id: {run_id!r}")

        candidate = self.runs_dir / run_id
        if relative_path is not None:
            candidate = candidate / relative_path

        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self.runs_dir):
            raise ValueError(f"unsafe path outside runs dir: {run_id!r}{f'/{relative_path}' if relative_path else ''}")
        return resolved
