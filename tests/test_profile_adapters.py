import json

import pytest

from backend.app.adapters.memray_adapter import MemrayAdapter
from backend.app.adapters.austin_adapter import AustinAdapter
from backend.app.adapters.pyinstrument_adapter import PyInstrumentAdapter
from backend.app.adapters.pyroscope_adapter import PyroscopeAdapter
from backend.app.adapters.pyspy_adapter import PySpyAdapter
from backend.app.adapters.scalene_adapter import ScaleneAdapter
from backend.app.adapters.registry import get_adapter, list_adapters
from backend.app.adapters.viztracer_adapter import VizTracerAdapter
from backend.app.services.profile_ingest import ProfileIngestService
from backend.app.services.profile_sessions import ProfileSession, ProfileSessionManager
from backend.app.storage.run_store import RunStore


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def assert_run_shape(profile):
    assert isinstance(profile.summary, dict)
    assert isinstance(profile.symbols, list)
    assert isinstance(profile.symbol_metrics, list)
    assert isinstance(profile.line_metrics, list)
    assert isinstance(profile.profile_samples, list)
    assert isinstance(profile.issues, list)


def test_pyspy_speedscope_parser(tmp_path):
    artifact = write_json(
        tmp_path / "profile.speedscope.json",
        {
            "shared": {
                "frames": [
                    {"name": "root", "file": "app/main.py", "line": 1},
                    {"name": "hot", "file": "app/service.py", "line": 10},
                    {"name": "cold", "file": "app/service.py", "line": 20},
                ]
            },
            "profiles": [{"type": "sampled", "unit": "samples", "samples": [[0, 1], [0, 1], [0, 2]], "weights": [1, 3, 1]}],
        },
    )

    profile = PySpyAdapter().parse(artifact, run_id="pyspy_run")

    assert_run_shape(profile)
    assert profile.profile_samples[0]["profile_kind"] == "cpu"
    assert profile.symbol_metrics[0]["cpu_pct"] == 80.0
    assert profile.issues[0]["issue_kind"] == "cpu_hotspot"


def test_austin_speedscope_parser(tmp_path):
    artifact = write_json(
        tmp_path / "profile.speedscope.json",
        {
            "shared": {
                "frames": [
                    {"name": "root", "file": "app/main.py", "line": 1},
                    {"name": "hot", "file": "app/service.py", "line": 10},
                    {"name": "cold", "file": "app/service.py", "line": 20},
                ]
            },
            "profiles": [{"type": "sampled", "unit": "samples", "samples": [[0, 1], [0, 1], [0, 2]], "weights": [1, 3, 1]}],
        },
    )

    profile = AustinAdapter().parse(artifact, run_id="austin_run")

    assert_run_shape(profile)
    assert profile.profiler_name == "austin"
    assert profile.profile_samples[0]["profile_kind"] == "cpu"
    assert profile.symbol_metrics[0]["cpu_pct"] == 80.0
    assert profile.raw_metadata["source_profiler"] == "austin"


def test_pyinstrument_json_tree_parser(tmp_path):
    artifact = write_json(
        tmp_path / "profile.json",
        {
            "duration": 0.12,
            "root_frame": {
                "function": "root",
                "file_path": "app/main.py",
                "line_no": 1,
                "time": 0.12,
                "children": [
                    {"function": "handler", "file_path": "app/routes.py", "line_no": 9, "time": 0.08, "children": []}
                ],
            },
        },
    )

    profile = PyInstrumentAdapter().parse(artifact, run_id="pyinstrument_run")

    assert_run_shape(profile)
    assert profile.summary["p95_ms"] == 120.0
    assert any(sample["profile_kind"] == "wall" for sample in profile.profile_samples)


def test_viztracer_trace_event_parser(tmp_path):
    artifact = write_json(
        tmp_path / "trace.json",
        {
            "traceEvents": [
                {"ph": "X", "name": "handler", "dur": 5000, "cat": "app/routes.py", "args": {"line": 12}},
                {"ph": "X", "name": "worker", "dur": 1000, "cat": "app/tasks.py", "args": {"line": 5}},
            ]
        },
    )

    profile = VizTracerAdapter().parse(artifact, run_id="viztracer_run")

    assert_run_shape(profile)
    assert profile.summary["p95_ms"] == 5.0
    assert profile.line_metrics[0]["wall_ms"] == 5.0


def test_scalene_line_json_parser(tmp_path):
    artifact = write_json(
        tmp_path / "scalene.json",
        {
            "files": {
                "app/service.py": {
                    "lines": {
                        "42": {
                            "n_cpu_percent_python": 30.0,
                            "n_cpu_percent_c": 12.5,
                            "copy_mb_per_s": 48.0,
                            "memory_mb": 80.0,
                            "leak_score": 0.5,
                        },
                        "43": {"cpu_pct": 5.0, "alloc_mb": 1.0},
                    }
                }
            }
        },
    )

    profile = ScaleneAdapter().parse(artifact, run_id="scalene_run")

    assert_run_shape(profile)
    assert profile.line_metrics[0]["line_no"] == 42
    assert profile.line_metrics[0]["cpu_pct"] == 42.5
    assert profile.line_metrics[0]["python_cpu_pct"] == 30.0
    assert profile.line_metrics[0]["native_cpu_pct"] == 12.5
    assert profile.line_metrics[0]["copy_mb_per_s"] == 48.0
    assert profile.summary["peak_alloc_mb"] == 80.0
    assert profile.issues[0]["issue_kind"] == "line_hotspot"


def test_scalene_top_level_list_payload_parser(tmp_path):
    artifact = write_json(
        tmp_path / "scalene.list.json",
        [
            {
                "file": "app/list.py",
                "line": 7,
                "n_cpu_percent_python": 3.0,
                "n_cpu_percent_c": 2.0,
                "copy_mb_s": 4.5,
            },
            {
                "file_path": "app/worker.py",
                "line_no": 9,
                "cpu_pct": 1.5,
                "alloc_mb": 2.0,
            },
        ],
    )

    profile = ScaleneAdapter().parse(artifact, run_id="scalene_run")

    assert_run_shape(profile)
    metrics = {(metric["file_path"], metric["line_no"]): metric for metric in profile.line_metrics}
    assert metrics[("app/list.py", 7)]["cpu_pct"] == 5.0
    assert metrics[("app/list.py", 7)]["copy_mb_per_s"] == 4.5
    assert metrics[("app/worker.py", 9)]["cpu_pct"] == 1.5
    assert profile.raw_metadata["line_count"] == 2


def test_scalene_line_metrics_list_payload_parser(tmp_path):
    artifact = write_json(
        tmp_path / "scalene.line_metrics.json",
        {
            "files": {
                "app/service.py": {
                    "line_metrics": [
                        {
                            "line_no": 11,
                            "n_cpu_percent_python": 4.0,
                            "n_cpu_percent_c": 1.0,
                            "copy_volume_mb_per_sec": 8.0,
                        },
                        {
                            "line": 12,
                            "cpu_pct": 2.5,
                            "alloc_mb": 7.0,
                        },
                    ]
                }
            }
        },
    )

    profile = ScaleneAdapter().parse(artifact, run_id="scalene_run")

    assert_run_shape(profile)
    metrics = {metric["line_no"]: metric for metric in profile.line_metrics}
    assert metrics[11]["cpu_pct"] == 5.0
    assert metrics[11]["copy_mb_per_s"] == 8.0
    assert metrics[12]["cpu_pct"] == 2.5
    assert profile.raw_metadata["line_count"] == 2


@pytest.mark.parametrize(
    "copy_field, expected",
    [
        ("copy_mb_per_sec", 6.25),
        ("copy_mbps", 7.5),
        ("copy_volume_mb_per_s", 9.75),
    ],
)
def test_scalene_copy_rate_aliases_are_preserved(tmp_path, copy_field, expected):
    artifact = write_json(
        tmp_path / f"scalene.{copy_field}.json",
        {
            "files": {
                "app/alias.py": {
                    "lines": {
                        "21": {
                            "cpu_pct": 1.0,
                            copy_field: expected,
                        }
                    }
                }
            }
        },
    )

    profile = ScaleneAdapter().parse(artifact, run_id="scalene_run")

    assert_run_shape(profile)
    assert profile.line_metrics[0]["line_no"] == 21
    assert profile.line_metrics[0]["copy_mb_per_s"] == expected


def test_memray_stats_json_parser(tmp_path):
    artifact = write_json(
        tmp_path / "memray.stats.json",
        {
            "metadata": {"peak_memory": 104857600},
            "largest_allocations_by_size": [
                {
                    "size": 52428800,
                    "count": 3,
                    "stack": [
                        {"function": "root", "filename": "app/main.py", "lineno": 1},
                        {"function": "allocate", "filename": "app/service.py", "lineno": 55},
                    ],
                }
            ],
        },
    )

    profile = MemrayAdapter().parse(artifact, run_id="memray_run")

    assert_run_shape(profile)
    assert profile.summary["peak_alloc_mb"] == 100.0
    assert profile.symbol_metrics[0]["alloc_mb"] == 50.0
    assert profile.profile_samples[0]["profile_kind"] == "alloc"


def test_memray_binary_requires_stats_json(tmp_path):
    artifact = tmp_path / "memray.bin"
    artifact.write_bytes(b"binary")

    with pytest.raises(ValueError):
        MemrayAdapter().parse(artifact, run_id="memray_run")


def test_memray_build_plan_uses_memray_run_and_stats_export(tmp_path):
    plan = MemrayAdapter().build_plan(output_dir=tmp_path, target=["python", "-m", "app"])

    assert plan.name == "memray"
    assert plan.command == [
        "memray",
        "run",
        "-o",
        str(tmp_path / "artifacts" / "memray" / "memray.bin"),
        "python",
        "-m",
        "app",
    ]
    assert plan.output_path == tmp_path / "artifacts" / "memray" / "memray.bin"
    assert "memray stats --json" in plan.notes


def test_memray_ingest_records_capture_profile_input_and_flamegraph_artifacts(tmp_path):
    stats_artifact = write_json(
        tmp_path / "memray.stats.json",
        {
            "metadata": {"peak_memory": 104857600},
            "largest_allocations_by_size": [
                {
                    "size": 52428800,
                    "count": 3,
                    "stack": [
                        {"function": "root", "filename": "app/main.py", "lineno": 1},
                        {"function": "allocate", "filename": "app/service.py", "lineno": 55},
                    ],
                }
            ],
        },
    )

    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    capture_path = tmp_path / "runs" / "memray_run" / "artifacts" / "memray" / "memray.bin"
    capture_path.parent.mkdir(parents=True, exist_ok=True)
    capture_path.write_bytes(b"memray capture")
    flamegraph_path = tmp_path / "runs" / "memray_run" / "artifacts" / "memray" / "flamegraph.html"
    flamegraph_path.write_text("<html></html>", encoding="utf-8")

    result = service.ingest(
        profiler="memray",
        artifact_path=stats_artifact,
        run_id="memray_run",
        additional_artifacts=[
            {
                "path": str(capture_path),
                "kind": "raw",
                "profiler": "memray",
                "role": "capture",
                "content_type": "application/octet-stream",
                "size_bytes": capture_path.stat().st_size,
            },
            {
                "path": str(flamegraph_path),
                "kind": "derived",
                "profiler": "memray",
                "role": "flamegraph",
                "content_type": "text/html",
                "size_bytes": flamegraph_path.stat().st_size,
            },
        ],
    )

    assert result["status"] == "created"
    manifest = store.read_artifact_manifest("memray_run")
    assert manifest["raw_artifact_path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert manifest["source_artifact_path"] == str(stats_artifact.resolve())
    assert manifest["artifacts"][0]["role"] == "profile_input"
    assert manifest["artifacts"][0]["path"].endswith("runs/memray_run/artifacts/memray/memray.stats.json")
    assert any(item["role"] == "capture" and item["path"] == str(capture_path) for item in manifest["artifacts"])
    assert any(item["role"] == "flamegraph" and item["path"] == str(flamegraph_path) for item in manifest["artifacts"])
    assert manifest["raw_metadata"]["record_count"] == 1


def test_ingest_preserves_artifact_and_writes_run(tmp_path):
    artifact = write_json(
        tmp_path / "profile.speedscope.json",
        {
            "shared": {"frames": [{"name": "root", "file": "app.py", "line": 1}, {"name": "hot", "file": "app.py", "line": 2}]},
            "profiles": [{"samples": [[0, 1]], "weights": [2]}],
        },
    )
    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    result = service.ingest(profiler="py-spy", artifact_path=artifact, run_id="ingested")

    assert result["status"] == "created"
    assert (tmp_path / "runs" / "ingested" / "artifacts" / "pyspy" / "profile.speedscope.json").exists()
    assert store.read_json("ingested", "normalized/profile_samples.json")[0]["value"] == 2


def test_ingest_applies_route_context_to_route_metrics_without_route_labels(tmp_path):
    artifact = write_json(
        tmp_path / "profile.speedscope.json",
        {
            "shared": {
                "frames": [
                    {"name": "root", "file": "app.py", "line": 1},
                    {"name": "hot", "file": "app.py", "line": 2},
                ]
            },
            "profiles": [{"samples": [[0, 1]], "weights": [1]}],
        },
    )

    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    result = service.ingest(
        profiler="py-spy",
        artifact_path=artifact,
        run_id="ingested",
        route="/v1/search",
        method="GET",
    )

    assert result["status"] == "created"
    assert store.read_json("ingested", "normalized/profile_samples.json")[0]["route"] == "/v1/search"
    assert store.read_json("ingested", "normalized/profile_samples.json")[0]["method"] == "GET"

    route_metrics = store.read_normalized_list("ingested", "route_metrics.json")
    assert len(route_metrics) == 1
    assert route_metrics[0]["route"] == "/v1/search"
    assert route_metrics[0]["method"] == "GET"
    assert route_metrics[0]["request_count"] == 1
    assert route_metrics[0]["source_profiler"] == "py-spy"


def test_planned_pyspy_attach_session(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    manager = ProfileSessionManager(store=store, ingest_service=ProfileIngestService(store=store))

    session = manager.start_attach(profiler="py-spy", pid=1234, run_id="planned", execute=False)

    assert session["status"] == "planned"
    assert session["command"][:5] == ["py-spy", "record", "--pid", "1234", "--format"]
    assert session["artifact_path"].endswith("runs/planned/artifacts/pyspy/profile.speedscope.json")
    assert store.read_json("planned", f"sessions/{session['session_id']}.json")["status"] == "planned"


def test_planned_austin_attach_session(tmp_path):
    store = RunStore(runs_dir=tmp_path / "runs")
    manager = ProfileSessionManager(store=store, ingest_service=ProfileIngestService(store=store))

    session = manager.start_attach(profiler="austin", pid=4321, run_id="planned_austin", execute=False)

    assert session["status"] == "planned"
    assert session["command"] == [
        "austin",
        "-o",
        str(tmp_path / "runs" / "planned_austin" / "artifacts" / "austin" / "profile.mojo"),
        "-p",
        "4321",
    ]
    assert session["artifact_path"].endswith("runs/planned_austin/artifacts/austin/profile.mojo")
    assert store.read_json("planned_austin", f"sessions/{session['session_id']}.json")["status"] == "planned"


def test_austin_attach_session_preserves_converted_artifact_and_capture_manifest(tmp_path, monkeypatch):
    store = RunStore(runs_dir=tmp_path / "runs")
    manager = ProfileSessionManager(store=store, ingest_service=ProfileIngestService(store=store))

    raw_capture = tmp_path / "runs" / "austin_attach_run" / "artifacts" / "austin" / "profile.mojo"
    raw_capture.parent.mkdir(parents=True, exist_ok=True)
    raw_capture.write_bytes(b"austin raw capture")

    converted_source = write_json(
        tmp_path / "converted" / "profile.speedscope.json",
        {
            "shared": {
                "frames": [
                    {"name": "root", "file": "app/main.py", "line": 1},
                    {"name": "hot", "file": "app/service.py", "line": 10},
                ]
            },
            "profiles": [{"type": "sampled", "unit": "samples", "samples": [[0, 1]], "weights": [3]}],
        },
    )

    class FakeProcess:
        returncode = 0

        def communicate(self):
            return "", ""

    session = ProfileSession(
        session_id="austin-session-1",
        run_id="austin_attach_run",
        profiler="austin",
        pid=4321,
        status="running",
        command=["austin"],
        artifact_path=raw_capture,
        process=FakeProcess(),
    )
    manager.sessions[session.session_id] = session

    monkeypatch.setattr(manager, "_convert_austin_artifact", lambda _session, _temp_dir: (converted_source, raw_capture))

    manager._wait_and_ingest(session_id=session.session_id, label="austin attach", scenario="attach_smoke")

    preserved_converted = tmp_path / "runs" / "austin_attach_run" / "artifacts" / "austin" / "profile.speedscope.json"
    assert preserved_converted.exists()

    manifest = store.read_artifact_manifest("austin_attach_run")
    assert manifest["raw_artifact_path"].endswith("runs/austin_attach_run/artifacts/austin/profile.mojo")
    assert manifest["source_artifact_path"].endswith("runs/austin_attach_run/artifacts/austin/profile.speedscope.json")
    assert manifest["artifacts"][0]["role"] == "capture"
    assert manifest["artifacts"][0]["path"].endswith("runs/austin_attach_run/artifacts/austin/profile.mojo")
    assert any(
        item["role"] == "profile_input"
        and item["path"].endswith("runs/austin_attach_run/artifacts/austin/profile.speedscope.json")
        for item in manifest["artifacts"]
    )
    assert manifest["raw_metadata"]["capture_path"].endswith("runs/austin_attach_run/artifacts/austin/profile.mojo")
    assert manifest["raw_metadata"]["converted_path"].endswith("runs/austin_attach_run/artifacts/austin/profile.speedscope.json")
    assert store.read_json("austin_attach_run", "sessions/austin-session-1.json")["status"] == "completed"


def test_pyinstrument_ingest_writes_route_metrics_and_manifest(tmp_path):
    artifact = write_json(
        tmp_path / "profile.json",
        {
            "duration": 0.12,
            "route": "/v1/search",
            "root_frame": {
                "function": "root",
                "file_path": "app/main.py",
                "line_no": 1,
                "time": 0.12,
                "children": [
                    {"function": "handler", "file_path": "app/routes.py", "line_no": 9, "time": 0.08, "children": []}
                ],
            },
        },
    )

    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    result = service.ingest(profiler="pyinstrument", artifact_path=artifact, run_id="ingested")

    assert result["status"] == "created"
    assert (tmp_path / "runs" / "ingested" / "artifacts" / "pyinstrument" / "profile.json").exists()

    route_metrics = store.read_normalized_list("ingested", "route_metrics.json")
    assert route_metrics[0]["route"] == "/v1/search"
    assert route_metrics[0]["source_profiler"] == "pyinstrument"

    manifest = store.read_artifact_manifest("ingested")
    assert manifest["manifest_version"] == 1
    assert manifest["raw_artifact_path"].endswith("runs/ingested/artifacts/pyinstrument/profile.json")
    assert manifest["artifacts"]


def test_austin_ingest_writes_route_metrics_and_manifest(tmp_path):
    artifact = write_json(
        tmp_path / "profile.speedscope.json",
        {
            "shared": {"frames": [{"name": "root", "file": "app/main.py", "line": 1}, {"name": "hot", "file": "app.py", "line": 2}]},
            "profiles": [{"samples": [[0, 1]], "weights": [2]}],
            "route": "/v1/search",
        },
    )

    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    result = service.ingest(profiler="austin", artifact_path=artifact, run_id="austin_ingested")

    assert result["status"] == "created"
    assert (tmp_path / "runs" / "austin_ingested" / "artifacts" / "austin" / "profile.speedscope.json").exists()

    route_metrics = store.read_normalized_list("austin_ingested", "route_metrics.json")
    assert route_metrics == []

    manifest = store.read_artifact_manifest("austin_ingested")
    assert manifest["profiler"] == "austin"
    assert manifest["raw_artifact_path"].endswith("runs/austin_ingested/artifacts/austin/profile.speedscope.json")


def test_pyroscope_parse_normalizes_series_and_label_routes(tmp_path):
    artifact = write_json(
        tmp_path / "profile.json",
        {
            "backend": "pyroscope",
            "app_name": "profboard-demo",
            "query": '{service_name="profboard-demo"}',
            "from": 1710000000,
            "until": 1710000600,
            "profile_type": "cpu",
            "token": "secret-token",
            "series": [
                {
                    "stack": [
                        {"name": "root", "file": "app/main.py", "line": 1},
                        {"name": "handler", "file": "app/routes.py", "line": 9},
                    ],
                    "value": 3,
                    "labels": {"route": "/v1/search"},
                },
                {
                    "stack": [
                        {"name": "root", "file": "app/main.py", "line": 1},
                        {"name": "worker", "file": "app/tasks.py", "line": 5},
                    ],
                    "value": 1,
                    "labels": {"path": "/v1/search"},
                },
            ],
        },
    )

    profile = PyroscopeAdapter().parse(artifact, run_id="pyroscope_run")

    assert_run_shape(profile)
    assert profile.profiler_name == "pyroscope"
    assert profile.raw_metadata == {
        "backend": "pyroscope",
        "app_name": "profboard-demo",
        "query": '{service_name="profboard-demo"}',
        "from": 1710000000,
        "until": 1710000600,
        "profile_type": "cpu",
    }
    assert profile.profile_samples[0]["route"] == "/v1/search"
    assert profile.profile_samples[1]["route"] == "/v1/search"
    assert profile.symbol_metrics[0]["cpu_pct"] == 75.0


def test_pyroscope_ingest_keeps_route_metrics_label_driven_and_sanitizes_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("PROFBOARD_ENABLE_PYROSCOPE", "1")
    artifact = write_json(
        tmp_path / "profile.json",
        {
            "metadata": {
                "backend": "pyroscope",
                "app_name": "profboard-demo",
                "query": '{service_name="profboard-demo"}',
                "from": 1710000000,
                "until": 1710000600,
                "profile_type": "memory:inuse_objects:count:space:bytes",
                "token": "secret-token",
            },
            "series": [
                {
                    "stack": [
                        {"name": "root", "file": "app/main.py", "line": 1},
                        {"name": "allocate", "file": "app/service.py", "line": 55},
                    ],
                    "value": 8,
                }
            ],
        },
    )

    store = RunStore(runs_dir=tmp_path / "runs")
    service = ProfileIngestService(store=store)

    result = service.ingest(profiler="pyroscope", artifact_path=artifact, run_id="pyroscope_ingested")

    assert result["status"] == "created"
    assert (tmp_path / "runs" / "pyroscope_ingested" / "artifacts" / "pyroscope" / "profile.json").exists()
    assert store.read_normalized_list("pyroscope_ingested", "route_metrics.json") == []

    manifest = store.read_artifact_manifest("pyroscope_ingested")
    assert manifest["profiler"] == "pyroscope"
    assert manifest["artifacts"][0]["role"] == "profile_input"
    assert manifest["artifacts"][0]["profiler"] == "pyroscope"
    assert manifest["raw_metadata"] == {
        "backend": "pyroscope",
        "app_name": "profboard-demo",
        "query": '{service_name="profboard-demo"}',
        "from": 1710000000,
        "until": 1710000600,
        "profile_type": "memory:inuse_objects:count:space:bytes",
    }


def test_pyroscope_registry_is_optional_until_enabled(monkeypatch):
    monkeypatch.delenv("PROFBOARD_ENABLE_PYROSCOPE", raising=False)
    assert all(adapter["name"] != "pyroscope" for adapter in list_adapters())
    with pytest.raises(KeyError):
        get_adapter("pyroscope")

    monkeypatch.setenv("PROFBOARD_ENABLE_PYROSCOPE", "1")
    adapters = list_adapters()
    pyroscope = next(adapter for adapter in adapters if adapter["name"] == "pyroscope")
    assert pyroscope == {
        "name": "pyroscope",
        "supports_attach": False,
        "supports_ingest": True,
        "backend_kind": "remote_profile_store",
        "optional": True,
        "configured": True,
    }
    assert isinstance(get_adapter("pyroscope"), PyroscopeAdapter)


def test_pyroscope_stays_optional_and_out_of_default_listing(tmp_path):
    names = [adapter["name"] for adapter in list_adapters()]

    assert "pyroscope" not in names
    assert {"py-spy", "austin", "pyinstrument", "viztracer", "scalene", "memray"}.issubset(names)

    plan = PyroscopeAdapter().build_plan(output_dir=tmp_path)
    assert plan.name == "pyroscope"
    assert plan.command == ["echo", "pyroscope is ingest-only in this MVP"]
    assert plan.output_path == tmp_path / "pyroscope" / "notes.txt"
    assert plan.notes == "Optional remote profile store backend. Use ingest artifacts, not live attach."
