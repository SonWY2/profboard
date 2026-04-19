from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.utils.fastapi_route_context import (
    current_profboard_method,
    current_profboard_route,
    install_profboard_route_context,
)


def test_install_profboard_route_context_adds_route_headers_and_context():
    app = FastAPI()
    install_profboard_route_context(app)

    @app.get("/v1/things/{thing_id}")
    async def thing_endpoint(thing_id: int) -> dict:
        return {
            "thing_id": thing_id,
            "route": current_profboard_route.get(),
            "method": current_profboard_method.get(),
        }

    client = TestClient(app)
    response = client.get("/v1/things/7")

    assert response.status_code == 200
    assert response.headers["X-ProfBoard-Route"] == "/v1/things/{thing_id}"
    assert response.headers["X-ProfBoard-Method"] == "GET"
    assert response.json() == {
        "thing_id": 7,
        "route": "/v1/things/{thing_id}",
        "method": "GET",
    }
