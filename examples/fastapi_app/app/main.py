from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from .services import search
from .profboard import current_profboard_method, current_profboard_route, install_profboard_route_context

app = FastAPI()
install_profboard_route_context(app)


class SearchRequest(BaseModel):
    query: str


@app.post("/v1/search")
async def search_endpoint(req: SearchRequest) -> dict:
    return search(req.query)


@app.get("/v1/items/{item_id}")
async def item_endpoint(item_id: int) -> dict:
    return {
        "item_id": item_id,
        "route": current_profboard_route.get(),
        "method": current_profboard_method.get(),
    }
