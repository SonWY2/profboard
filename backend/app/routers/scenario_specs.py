from __future__ import annotations

from fastapi import APIRouter

from backend.app.services.scenario_specs import (
    ScenarioSpecValidateRequest,
    ScenarioSpecValidationResult,
    validate_scenario_spec_file,
)

router = APIRouter(prefix="/scenario-specs", tags=["scenario-specs"])


@router.post("/validate", response_model=ScenarioSpecValidationResult)
def validate(req: ScenarioSpecValidateRequest):
    return validate_scenario_spec_file(req.scenario_path)
