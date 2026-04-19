from pathlib import Path

from backend.app.services.static_analyzer import StaticAnalyzer


def test_static_analyzer_example_app():
    example_path = Path(__file__).resolve().parents[1] / "examples" / "fastapi_app"
    payload = StaticAnalyzer().analyze(example_path, run_id="test_static")
    assert payload["meta"]["run_id"] == "test_static"
    assert len(payload["symbols"]) > 0
    assert any(x["kind"] in {"route", "function"} for x in payload["symbols"])
