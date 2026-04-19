from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel

from .services import search

app = FastAPI()


class SearchRequest(BaseModel):
    query: str


@app.post("/v1/search")
async def search_endpoint(req: SearchRequest) -> dict:
    return search(req.query)
