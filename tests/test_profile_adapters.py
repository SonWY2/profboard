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
from backend.app.services.profile_sessions import ProfileSessionManager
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
                        "42": {"n_cpu_percent_python": 30.0, "memory_mb": 80.0, "leak_score": 0.5},
                        "43": {"cpu_pct": 5.0, "alloc_mb": 1.0},
                    }
                }
            }
        },
    )

    profile = ScaleneAdapter().parse(artifact, run_id="scalene_run")

    assert_run_shape(profile)
    assert profile.line_metrics[0]["line_no"] == 42
    assert profile.summary["peak_alloc_mb"] == 80.0
    assert profile.issues[0]["issue_kind"] == "line_hotspot"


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
