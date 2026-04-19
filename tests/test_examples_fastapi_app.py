from __future__ import annotations

from fastapi.testclient import TestClient

from examples.fastapi_app.app.main import app


def test_example_fastapi_app_emits_profboard_route_context_for_item_route():
    client = TestClient(app)

    response = client.get("/v1/items/42")

    assert response.status_code == 200
    assert response.headers["X-ProfBoard-Route"] == "/v1/items/{item_id}"
    assert response.headers["X-ProfBoard-Method"] == "GET"
    assert response.json() == {
        "item_id": 42,
        "route": "/v1/items/{item_id}",
        "method": "GET",
    }
