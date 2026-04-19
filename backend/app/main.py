from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.routers.analysis import router as analysis_router
from backend.app.routers.ci import router as ci_router
from backend.app.routers.exports import router as exports_router
from backend.app.routers.profiles import router as profiles_router
from backend.app.routers.scenario_groups import router as scenario_groups_router
from backend.app.routers.scenario_specs import router as scenario_specs_router
from backend.app.routers.scenarios import router as scenarios_router
from backend.app.routers.watch import router as watch_router
from backend.app.routers.runs import router as runs_router

app = FastAPI(title="ProfBoard MVP", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(runs_router)
app.include_router(exports_router)
app.include_router(analysis_router)
app.include_router(scenario_specs_router)
app.include_router(scenario_groups_router)
app.include_router(scenarios_router)
app.include_router(watch_router)
app.include_router(profiles_router)
app.include_router(ci_router)
