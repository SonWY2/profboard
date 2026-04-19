from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.services.scenario_specs import load_scenario_spec_file


def _client() -> TestClient:
    return TestClient(app)


def test_load_scenario_spec_file_accepts_yaml_and_preserves_core_fields(tmp_path):
    spec_path = tmp_path / "api_smoke.yml"
    spec_path.write_text(
        """
version: 1
id: api_smoke
type: http_replay
project:
  name: sample-service
  root: /abs/sample-service
run:
  repeats: 5
  warmup: 1
http:
  base_url: http://127.0.0.1:8000
server:
  mode: external
requests:
  - name: health
    method: GET
    path: /health
""".strip(),
        encoding="utf-8",
    )

    spec = load_scenario_spec_file(spec_path)

    assert spec.id == "api_smoke"
    assert spec.type == "http_replay"
    assert spec.project.name == "sample-service"
    assert spec.run.repeats == 5
    assert spec.requests[0].path == "/health"
    assert spec.requests[0].name == "health"


def test_validate_endpoint_accepts_valid_spec_and_returns_summary(tmp_path):
    spec_path = tmp_path / "api_smoke.yml"
    spec_path.write_text(
        """
version: 1
id: api_smoke
type: http_replay
project:
  name: sample-service
  root: /abs/sample-service
http:
  base_url: http://127.0.0.1:8000
server:
  mode: external
requests:
  - method: GET
    path: /health
""".strip(),
        encoding="utf-8",
    )

    response = _client().post("/scenario-specs/validate", json={"scenario_path": str(spec_path)})

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["scenario_id"] == "api_smoke"
    assert body["scenario_type"] == "http_replay"
    assert body["request_count"] == 1
    assert body["errors"] == []


def test_validate_endpoint_reports_invalid_type_and_unsafe_path(tmp_path):
    invalid_path = tmp_path / "broken.yml"
    invalid_path.write_text(
        """
version: 1
id: broken
type: not_a_real_type
project:
  name: sample-service
  root: /abs/sample-service
""".strip(),
        encoding="utf-8",
    )

    invalid_response = _client().post("/scenario-specs/validate", json={"scenario_path": str(invalid_path)})
    unsafe_response = _client().post("/scenario-specs/validate", json={"scenario_path": "relative/path.yml"})

    assert invalid_response.status_code == 200
    invalid_body = invalid_response.json()
    assert invalid_body["valid"] is False
    assert invalid_body["errors"]
    assert any("type" in error or "literal" in error.lower() for error in invalid_body["errors"])

    assert unsafe_response.status_code == 200
    unsafe_body = unsafe_response.json()
    assert unsafe_body["valid"] is False
    assert "absolute path" in unsafe_body["errors"][0]


def test_validate_endpoint_rejects_missing_requests_for_http_replay(tmp_path):
    spec_path = tmp_path / "missing_requests.yml"
    spec_path.write_text(
        """
version: 1
id: missing_requests
type: http_replay
project:
  name: sample-service
  root: /abs/sample-service
http:
  base_url: http://127.0.0.1:8000
""".strip(),
        encoding="utf-8",
    )

    response = _client().post("/scenario-specs/validate", json={"scenario_path": str(spec_path)})

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert any("requests" in error for error in body["errors"])
