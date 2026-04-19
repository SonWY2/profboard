from __future__ import annotations

import importlib
import json
import io
import tarfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.storage.run_store import RunStore


def _ci_import_route_available() -> bool:
    return any(getattr(route, "path", None) == "/ci/import" and "POST" in getattr(route, "methods", set()) for route in app.routes)


def _patch_route_scoped_stores(monkeypatch, store: RunStore) -> None:
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        module_name = getattr(endpoint, "__module__", None)
        if not module_name:
            continue
        module = importlib.import_module(module_name)
        if hasattr(module, "store"):
            monkeypatch.setattr(module, "store", store)
        for value in vars(module).values():
            if hasattr(value, "store"):
                monkeypatch.setattr(value, "store", store, raising=False)


def _normalize_ci_import_response(body: dict[str, object]) -> dict[str, object]:
    def pick(*names: str) -> object:
        for name in names:
            if name in body:
                return body[name]
        raise AssertionError(f"missing import response field, expected one of: {', '.join(names)}")

    return {
        "run_id": pick("run_id", "id"),
        "status": pick("status", "state"),
        "source_kind": pick("source_kind", "source_type", "kind"),
        "source_path": pick("source_path", "source", "source_dir"),
        "imported_path": pick("imported_path", "imported_dir", "path"),
        "manifest_path": pick("manifest_path", "artifact_manifest_path"),
        "file_count": pick("file_count", "imported_file_count", "artifact_count"),
        "warnings": pick("warnings", "warning_messages", "messages"),
    }


def _write_json(path: Path, payload: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _build_ci_import_source(root: Path, run_id: str) -> Path:
    source = root / f"{run_id}-source"
    (source / "normalized").mkdir(parents=True)
    (source / "artifacts" / "raw").mkdir(parents=True)
    _write_json(
        source / "meta.json",
        {
            "run_id": run_id,
            "label": f"{run_id} label",
            "created_at": "2026-04-18T10:00:00",
            "scenario": "ci_import",
            "target": "demo",
            "tools_used": ["ci-import"],
        },
    )
    _write_json(source / "normalized" / "summary.json", {"cpu_total_pct": 1.0, "peak_alloc_mb": 2.0, "p95_ms": 3.0, "total_issues": 0})
    _write_json(source / "normalized" / "issues.json", [])
    _write_json(source / "artifacts" / "raw" / "profile.json", {"samples": []})
    _write_json(
        source / "artifacts" / "manifest.json",
        {
            "manifest_version": 1,
            "profiler": "ci-import",
            "raw_artifact_path": str(source / "artifacts" / "raw" / "profile.json"),
            "source_artifact_path": str(source),
            "raw_metadata": {"artifact_path": str(source / "artifacts" / "raw" / "profile.json")},
            "artifacts": [],
            "normalized_files": ["normalized/issues.json", "normalized/summary.json"],
        },
    )
    return source


def _zip_source(source: Path, archive_path: Path) -> Path:
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(source))
    return archive_path


def _tar_source(source: Path, archive_path: Path) -> Path:
    with tarfile.open(archive_path, "w:gz") as tf:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                tf.add(path, arcname=str(path.relative_to(source)))
    return archive_path


def _malicious_zip_archive(archive_path: Path) -> Path:
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../evil.txt", "boom")
    return archive_path


def _malicious_tar_archive(archive_path: Path) -> Path:
    with tarfile.open(archive_path, "w:gz") as tf:
        info = tarfile.TarInfo("../evil.txt")
        payload = b"boom"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    return archive_path


def _post_ci_import(client: TestClient, source_path: Path, run_id: str, *, source_kind: str, overwrite: bool = True):
    return client.post(
        "/ci/import",
        json={
            "source_kind": source_kind,
            "source_path": str(source_path),
            "run_id": run_id,
            "overwrite": overwrite,
        },
    )


pytestmark = pytest.mark.skipif(not _ci_import_route_available(), reason="POST /ci/import is not available in this checkout")


@pytest.fixture
def ci_api_client(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    _patch_route_scoped_stores(monkeypatch, store)
    return TestClient(app), store


@pytest.mark.parametrize(
    ("source_builder", "expected_source_kinds", "run_id", "source_kind"),
    [
        (lambda root, run_id: _build_ci_import_source(root, run_id), {"directory", "dir", "local_dir"}, "ci_import_dir", "directory"),
        (lambda root, run_id: _zip_source(_build_ci_import_source(root, run_id), root / f"{run_id}.zip"), {"zip", "zip_archive"}, "ci_import_zip", "zip"),
        (lambda root, run_id: _tar_source(_build_ci_import_source(root, run_id), root / f"{run_id}.tar.gz"), {"tar", "tar.gz", "tar_gz", "tarball"}, "ci_import_tar", "tar"),
    ],
)
def test_ci_import_supports_local_directories_and_archives(ci_api_client, tmp_path, source_builder, expected_source_kinds, run_id, source_kind):
    client, store = ci_api_client
    source = source_builder(tmp_path, run_id)

    response = _post_ci_import(client, source, run_id, source_kind=source_kind)

    assert response.status_code == 200
    body = _normalize_ci_import_response(response.json())
    assert body["run_id"] == run_id
    assert body["status"] in {"created", "imported", "ok"}
    assert body["source_kind"] in expected_source_kinds
    assert body["source_path"] == str(source)
    assert Path(str(body["imported_path"])) == store.run_dir(run_id)
    assert body["manifest_path"] == str(store.run_dir(run_id) / "artifacts" / "manifest.json")
    assert body["file_count"] == 5
    assert body["warnings"] == []
    assert store.read_json(run_id, "meta.json")["run_id"] == run_id
    assert store.read_json(run_id, "normalized/summary.json")["cpu_total_pct"] == 1.0
    assert store.read_json(run_id, "normalized/issues.json") == []


@pytest.mark.parametrize(
    ("archive_builder", "run_id", "source_kind"),
    [
        (_malicious_zip_archive, "ci_import_traversal_zip", "zip"),
        (_malicious_tar_archive, "ci_import_traversal_tar", "tar"),
    ],
)
def test_ci_import_rejects_archive_path_traversal(ci_api_client, tmp_path, archive_builder, run_id, source_kind):
    client, store = ci_api_client
    archive = archive_builder(tmp_path / (f"{run_id}.zip" if source_kind == "zip" else f"{run_id}.tar.gz"))

    response = _post_ci_import(client, archive, run_id, source_kind=source_kind)

    assert response.status_code in {400, 422}
    detail = response.json().get("detail")
    assert isinstance(detail, (str, dict, list))
    assert "travers" in str(detail).lower() or "unsafe" in str(detail).lower() or "outside" in str(detail).lower()
    assert store.list_run_ids() == []


def test_ci_import_overwrite_false_rejects_existing_run(ci_api_client, tmp_path):
    client, store = ci_api_client
    run_id = "ci_import_existing"
    source = _build_ci_import_source(tmp_path, run_id)
    store.write_run(
        run_id,
        meta={"run_id": run_id, "label": "existing", "created_at": "2026-04-18T09:00:00"},
        summary={"cpu_total_pct": 0.0, "peak_alloc_mb": 0.0, "p95_ms": 0.0, "total_issues": 0},
        symbols=[],
        edges=[],
        symbol_metrics=[],
        line_metrics=[],
        profile_samples=[],
        issues=[],
    )

    response = _post_ci_import(client, source, run_id, source_kind="directory", overwrite=False)

    assert response.status_code in {400, 409}
    detail = response.json().get("detail")
    assert "overwrite" in str(detail).lower() or "exist" in str(detail).lower() or "conflict" in str(detail).lower()
    assert store.read_json(run_id, "meta.json")["label"] == "existing"
    assert store.read_json(run_id, "normalized/summary.json")["cpu_total_pct"] == 0.0
