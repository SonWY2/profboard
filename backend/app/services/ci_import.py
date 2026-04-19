from __future__ import annotations

import json
import shutil
import stat
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from backend.app.schemas import CIImportRequest
from backend.app.storage.run_store import RunStore


META_OVERRIDE_FIELDS = (
    "label",
    "scenario",
    "target",
    "baseline_of",
    "repo_root",
    "git_sha",
    "git_branch",
    "git_ref",
    "git_base_sha",
    "git_head_sha",
)


class CIImportService:
    def __init__(self, store: RunStore | None = None) -> None:
        self.store = store or RunStore()

    def import_run(self, req: CIImportRequest) -> dict[str, Any]:
        source = Path(req.source_path).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(f"import source not found: {source}")

        warnings: list[str] = []
        with tempfile.TemporaryDirectory(prefix="profboard-ci-import-") as extract_dir:
            import_root = self._prepare_source(req.source_kind, source, Path(extract_dir))
            source_run_root = _locate_run_root(import_root)
            source_meta = _read_meta(source_run_root / "meta.json")
            run_id = str(req.run_id or source_meta.get("run_id") or "")
            if not run_id:
                raise ValueError("meta.json must include run_id unless run_id override is provided")

            target = self.store.run_dir(run_id)
            if target.exists() and not req.overwrite:
                raise ValueError(f"target run already exists: {run_id}; set overwrite=true to replace it")

            meta = _apply_meta_overrides(source_meta, req, run_id, warnings)
            if not (source_run_root / "normalized").is_dir():
                warnings.append("normalized/ directory is missing; imported run may have limited API data")
            if not (source_run_root / "artifacts").is_dir():
                warnings.append("artifacts/ directory is missing; generated a minimal artifact manifest")

            source_manifest = source_run_root / "artifacts" / "manifest.json"
            source_manifest_exists = source_manifest.is_file() and not source_manifest.is_symlink()
            tmp_target = Path(
                tempfile.mkdtemp(prefix=f".{run_id}.import-", dir=self.store.runs_dir)
            ).resolve()
            try:
                _copy_run_tree(source_run_root, tmp_target, warnings)
                _write_json(tmp_target / "meta.json", meta)

                if target.exists():
                    shutil.rmtree(target)
                tmp_target.rename(target)

                if source_manifest_exists:
                    manifest_path = _rewrite_copied_manifest(
                        target,
                        source_run_root=source_run_root,
                        source_path=source,
                        source_kind=req.source_kind,
                        warnings=warnings,
                    )
                else:
                    warnings.append("artifacts/manifest.json was missing; generated import manifest")
                    manifest_path = self.store.write_artifact_manifest(
                        run_id,
                        _build_import_manifest(
                            run_dir=target,
                            source_kind=req.source_kind,
                            source_path=source,
                            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        ),
                    )
            except Exception:
                if tmp_target.exists():
                    shutil.rmtree(tmp_target)
                raise

        return {
            "run_id": run_id,
            "status": "imported",
            "source_kind": req.source_kind,
            "source_path": str(source),
            "imported_path": str(target),
            "manifest_path": str(manifest_path),
            "file_count": _count_files(target),
            "warnings": warnings,
        }

    def _prepare_source(self, source_kind: str, source: Path, extract_dir: Path) -> Path:
        if source_kind == "directory":
            if not source.is_dir():
                raise ValueError(f"directory import source is not a directory: {source}")
            return source

        if not source.is_file():
            raise ValueError(f"{source_kind} import source is not a file: {source}")

        if source_kind == "zip":
            _extract_zip(source, extract_dir)
            return extract_dir

        if source_kind == "tar":
            _extract_tar(source, extract_dir)
            return extract_dir

        raise ValueError(f"unsupported source_kind: {source_kind}")


def _extract_zip(source: Path, dest: Path) -> None:
    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                if _is_archive_root_entry(info.filename):
                    continue
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise ValueError(f"zip archive contains unsupported symlink: {info.filename}")
                target = _safe_archive_target(dest, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid zip archive: {source}") from exc


def _extract_tar(source: Path, dest: Path) -> None:
    try:
        with tarfile.open(source, "r:*") as archive:
            for member in archive.getmembers():
                if _is_archive_root_entry(member.name):
                    continue
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError(f"tar archive contains unsupported member: {member.name}")
                target = _safe_archive_target(dest, member.name)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    raise ValueError(f"tar archive contains unsupported member: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = archive.extractfile(member)
                if src is None:
                    raise ValueError(f"tar archive member could not be read: {member.name}")
                with src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    except tarfile.TarError as exc:
        raise ValueError(f"invalid tar archive: {source}") from exc


def _safe_archive_target(dest: Path, member_name: str) -> Path:
    normalized = member_name.replace("\\", "/")
    rel = PurePosixPath(normalized)
    if (
        not normalized
        or rel.is_absolute()
        or PureWindowsPath(normalized).drive
        or any(part in {"", ".", ".."} for part in rel.parts)
    ):
        raise ValueError(f"archive contains unsafe path: {member_name}")

    target = (dest / Path(*rel.parts)).resolve(strict=False)
    resolved_dest = dest.resolve(strict=False)
    if not target.is_relative_to(resolved_dest):
        raise ValueError(f"archive contains path outside extraction root: {member_name}")
    return target


def _is_archive_root_entry(member_name: str) -> bool:
    return member_name.replace("\\", "/").strip("/") in {"", "."}


def _locate_run_root(root: Path) -> Path:
    direct_meta = root / "meta.json"
    if direct_meta.is_file() and not direct_meta.is_symlink():
        return root

    candidates = sorted(
        path
        for path in root.rglob("meta.json")
        if path.is_file() and not path.is_symlink()
    )
    if not candidates:
        raise ValueError("meta.json not found in import source")
    if len(candidates) > 1:
        locations = ", ".join(str(path.parent) for path in candidates[:5])
        raise ValueError(f"multiple meta.json files found; provide one run tree: {locations}")
    return candidates[0].parent


def _read_meta(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as f:
            payload = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid meta.json: {path}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"meta.json must contain an object: {path}")
    return payload


def _apply_meta_overrides(
    meta: dict[str, Any],
    req: CIImportRequest,
    run_id: str,
    warnings: list[str],
) -> dict[str, Any]:
    payload = dict(meta)
    source_run_id = str(payload.get("run_id") or "")
    if source_run_id and source_run_id != run_id:
        warnings.append(f"run_id overridden from {source_run_id} to {run_id}")
    payload["run_id"] = run_id
    if not payload.get("label"):
        payload["label"] = run_id
    if not payload.get("created_at"):
        payload["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for field in META_OVERRIDE_FIELDS:
        value = getattr(req, field)
        if value is not None:
            payload[field] = value
    if req.tools_used is not None:
        payload["tools_used"] = req.tools_used
    elif not isinstance(payload.get("tools_used"), list):
        payload["tools_used"] = []
    return payload


def _copy_run_tree(source_root: Path, target_root: Path, warnings: list[str]) -> None:
    target_root.mkdir(parents=True, exist_ok=True)
    for path in sorted(source_root.rglob("*")):
        rel = path.relative_to(source_root)
        rel_text = rel.as_posix()
        target = target_root / rel
        if path.is_symlink():
            warnings.append(f"skipped symlink: {rel_text}")
            continue
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def _build_import_manifest(
    *,
    run_dir: Path,
    source_kind: str,
    source_path: Path,
    generated_at: str,
) -> dict[str, Any]:
    normalized_files = _relative_files(run_dir, run_dir / "normalized")
    artifact_files = [
        rel
        for rel in _relative_files(run_dir, run_dir / "artifacts")
        if rel != "artifacts/manifest.json"
    ]

    artifacts: list[dict[str, Any]] = [
        {
            "path": rel,
            "kind": "normalized",
            "profiler": "ci_import",
            "role": Path(rel).stem,
            "content_type": "application/json" if rel.endswith(".json") else _content_type_for(Path(rel)),
            "size_bytes": (run_dir / rel).stat().st_size if (run_dir / rel).exists() else None,
        }
        for rel in normalized_files
    ]
    artifacts.extend(
        {
            "path": str(run_dir / rel),
            "kind": "report" if rel.startswith("artifacts/reports/") else "raw",
            "profiler": "ci_import",
            "role": Path(rel).stem,
            "content_type": _content_type_for(Path(rel)),
            "size_bytes": (run_dir / rel).stat().st_size if (run_dir / rel).exists() else None,
        }
        for rel in artifact_files
    )

    raw_artifact_path = None
    if artifact_files:
        raw_artifact_path = str(run_dir / artifact_files[0])

    return {
        "manifest_version": 1,
        "profiler": "ci_import",
        "raw_artifact_path": raw_artifact_path,
        "source_artifact_path": str(source_path),
        "raw_metadata": {"source_kind": source_kind},
        "artifacts": artifacts,
        "generated_at": generated_at,
        "normalized_files": normalized_files,
    }


def _rewrite_copied_manifest(
    run_dir: Path,
    *,
    source_run_root: Path,
    source_path: Path,
    source_kind: str,
    warnings: list[str],
) -> Path:
    manifest_path = run_dir / "artifacts" / "manifest.json"
    try:
        with manifest_path.open("r", encoding="utf-8") as f:
            payload = json.load(f)
    except FileNotFoundError:
        warnings.append("source manifest was missing after copy; generated import manifest")
        return manifest_path
    except json.JSONDecodeError:
        warnings.append("source manifest was invalid after copy; generated import manifest")
        return _write_import_manifest(run_dir, source_path, source_kind)

    if not isinstance(payload, dict):
        payload = {}

    payload["manifest_version"] = int(payload.get("manifest_version") or 1)
    payload["profiler"] = payload.get("profiler") or "ci_import"
    payload["source_artifact_path"] = str(source_path)
    payload["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload["normalized_files"] = _relative_files(run_dir, run_dir / "normalized")

    raw_metadata = payload.get("raw_metadata")
    if not isinstance(raw_metadata, dict):
        raw_metadata = {}
    raw_metadata = {**raw_metadata, "source_kind": source_kind}
    payload["raw_metadata"] = raw_metadata

    if payload.get("raw_artifact_path") is not None:
        payload["raw_artifact_path"] = _rewrite_path_value(
            payload["raw_artifact_path"],
            source_run_root=source_run_root,
            target_run_root=run_dir,
            absolute_if_relative=True,
        )
    else:
        artifact_candidates = _artifact_paths(run_dir)
        payload["raw_artifact_path"] = str(artifact_candidates[0]) if artifact_candidates else None

    artifacts = payload.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        payload["artifacts"] = [
            _rewrite_artifact_entry(entry, source_run_root=source_run_root, target_run_root=run_dir)
            for entry in artifacts
            if isinstance(entry, dict)
        ]
    else:
        payload["artifacts"] = _build_artifact_entries(run_dir)

    _write_json(manifest_path, payload)
    return manifest_path


def _write_import_manifest(run_dir: Path, source_path: Path, source_kind: str) -> Path:
    manifest_path = run_dir / "artifacts" / "manifest.json"
    payload = _build_import_manifest(
        run_dir=run_dir,
        source_kind=source_kind,
        source_path=source_path,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    _write_json(manifest_path, payload)
    return manifest_path


def _build_artifact_entries(run_dir: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in _artifact_paths(run_dir):
        rel = path.relative_to(run_dir).as_posix()
        entries.append(
            {
                "path": str(path),
                "kind": "report" if rel.startswith("artifacts/reports/") else "raw",
                "profiler": "ci_import",
                "role": Path(rel).stem,
                "content_type": _content_type_for(path),
                "size_bytes": path.stat().st_size if path.exists() else None,
            }
        )
    return entries


def _artifact_paths(run_dir: Path) -> list[Path]:
    artifacts_dir = run_dir / "artifacts"
    if not artifacts_dir.is_dir():
        return []
    return sorted(
        path
        for path in artifacts_dir.rglob("*")
        if path.is_file() and not path.is_symlink() and path.name != "manifest.json"
    )


def _rewrite_artifact_entry(
    entry: dict[str, Any],
    *,
    source_run_root: Path,
    target_run_root: Path,
) -> dict[str, Any]:
    payload = dict(entry)
    path_value = payload.get("path")
    if isinstance(path_value, str):
        payload["path"] = _rewrite_path_value(
            path_value,
            source_run_root=source_run_root,
            target_run_root=target_run_root,
            absolute_if_relative=path_value.startswith("artifacts/"),
        )
    return payload


def _rewrite_path_value(
    path_value: str,
    *,
    source_run_root: Path,
    target_run_root: Path,
    absolute_if_relative: bool = False,
) -> str:
    path = Path(path_value)
    if path.is_absolute():
        try:
            relative = path.relative_to(source_run_root)
        except ValueError:
            return path_value
        return str(target_run_root / relative)

    if absolute_if_relative:
        source_candidate = source_run_root / path
        if source_candidate.exists():
            return str(target_run_root / path)
    return path_value


def _relative_files(run_dir: Path, root: Path) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(
        path.relative_to(run_dir).as_posix()
        for path in root.rglob("*")
        if path.is_file() and not path.is_symlink()
    )


def _count_files(root: Path) -> int:
    return sum(1 for path in root.rglob("*") if path.is_file() and not path.is_symlink())


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _content_type_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "application/json"
    if suffix == ".jsonl":
        return "application/jsonl"
    if suffix == ".md":
        return "text/markdown"
    if suffix in {".txt", ".log"}:
        return "text/plain"
    return "application/octet-stream"
