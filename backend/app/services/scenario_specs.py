from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from backend.app.schemas import ScenarioRequestStep

try:
    import yaml
except Exception:  # pragma: no cover - optional import fallback
    yaml = None


class ScenarioProjectSpec(BaseModel):
    name: str | None = None
    root: str

    @model_validator(mode="after")
    def _validate_root(self) -> "ScenarioProjectSpec":
        if not Path(self.root).expanduser().is_absolute():
            raise ValueError("project.root must be an absolute path")
        return self


class ScenarioRunSpec(BaseModel):
    repeats: int = Field(default=1, ge=1, le=100)
    warmup: int = Field(default=0, ge=0, le=100)
    timeout_seconds: int = Field(default=10, ge=1, le=300)


class ScenarioAggregateSpec(BaseModel):
    strategy: Literal["median", "mean"] = "median"
    drop_highest: int = Field(default=0, ge=0)
    drop_lowest: int = Field(default=0, ge=0)
    noisy_threshold_cv: float = Field(default=0.25, ge=0.0)


class ScenarioBaselineSpec(BaseModel):
    select: Literal["latest_successful_same_scenario", "latest_successful_same_target", "none"] = (
        "latest_successful_same_scenario"
    )


class ScenarioSetupSpec(BaseModel):
    env: dict[str, str] = Field(default_factory=dict)
    before_group: list[str] = Field(default_factory=list)
    before_each: list[str] = Field(default_factory=list)
    python: list[str] = Field(default_factory=list)


class ScenarioHealthcheckSpec(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    path: str


class ScenarioServerSpec(BaseModel):
    mode: Literal["external", "managed", "none"] = "external"
    command: str | None = None
    cwd: str | None = None
    healthcheck: ScenarioHealthcheckSpec | None = None
    ready_timeout_seconds: int = Field(default=30, ge=1, le=600)


class ScenarioHttpSpec(BaseModel):
    base_url: str


class ScenarioCommandSpec(BaseModel):
    run: str
    cwd: str | None = None


class ScenarioProfilerSpec(BaseModel):
    name: str = "py-spy"
    output_format: Literal["speedscope", "json", "text"] = "speedscope"


class ScenarioAppSpec(BaseModel):
    import_path: str = Field(alias="import")


class ScenarioRequestSpec(ScenarioRequestStep):
    name: str | None = None


class ScenarioSpec(BaseModel):
    version: int = 1
    id: str
    type: Literal["http_replay", "pytest_profile", "asgi_replay"]
    project: ScenarioProjectSpec
    run: ScenarioRunSpec = Field(default_factory=ScenarioRunSpec)
    aggregate: ScenarioAggregateSpec = Field(default_factory=ScenarioAggregateSpec)
    baseline: ScenarioBaselineSpec = Field(default_factory=ScenarioBaselineSpec)
    setup: ScenarioSetupSpec = Field(default_factory=ScenarioSetupSpec)
    server: ScenarioServerSpec | None = None
    http: ScenarioHttpSpec | None = None
    command: ScenarioCommandSpec | None = None
    profiler: ScenarioProfilerSpec | None = None
    app: ScenarioAppSpec | None = None
    dependency_overrides: dict[str, str] = Field(default_factory=dict)
    requests: list[ScenarioRequestSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_type_specific_contracts(self) -> "ScenarioSpec":
        errors: list[str] = []

        if self.type == "http_replay":
            if self.http is None:
                errors.append("http section is required for http_replay")
            if not self.requests:
                errors.append("requests must not be empty for http_replay")
        elif self.type == "pytest_profile":
            if self.command is None or not self.command.run.strip():
                errors.append("command.run is required for pytest_profile")
        elif self.type == "asgi_replay":
            if self.app is None or not self.app.import_path.strip():
                errors.append("app.import is required for asgi_replay")
            if not self.requests:
                errors.append("requests must not be empty for asgi_replay")

        if self.server is not None and self.server.mode == "managed":
            if not self.server.command:
                errors.append("server.command is required when server.mode is managed")
            if self.server.healthcheck is None:
                errors.append("server.healthcheck is required when server.mode is managed")

        if self.server is not None and self.server.mode == "none" and self.server.command:
            errors.append("server.command must be omitted when server.mode is none")

        if errors:
            raise ValueError("; ".join(errors))
        return self


class ScenarioSpecValidateRequest(BaseModel):
    scenario_path: str


class ScenarioSpecValidationResult(BaseModel):
    valid: bool
    scenario_path: str
    resolved_path: str | None = None
    scenario_id: str | None = None
    scenario_type: str | None = None
    version: int | None = None
    request_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def validate_scenario_spec_path(scenario_path: str | Path) -> tuple[Path, ScenarioSpec]:
    path = Path(scenario_path).expanduser()
    if not path.is_absolute():
        raise ValueError("scenario_path must be an absolute path")

    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise FileNotFoundError(f"scenario spec not found: {resolved}")

    spec = load_scenario_spec_file(resolved)
    return resolved, spec


def load_scenario_spec_file(path: Path) -> ScenarioSpec:
    payload = _load_payload(path)
    try:
        return ScenarioSpec.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(_format_validation_errors(exc)) from exc


def validate_scenario_spec_file(path: Path) -> ScenarioSpecValidationResult:
    try:
        resolved, spec = validate_scenario_spec_path(path)
    except (FileNotFoundError, ValueError) as exc:
        return ScenarioSpecValidationResult(
            valid=False,
            scenario_path=str(path),
            errors=[str(exc)],
        )

    return ScenarioSpecValidationResult(
        valid=True,
        scenario_path=str(path),
        resolved_path=str(resolved),
        scenario_id=spec.id,
        scenario_type=spec.type,
        version=spec.version,
        request_count=len(spec.requests),
        warnings=_collect_warnings(spec),
    )


def _load_payload(path: Path) -> Any:
    raw = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in {".yml", ".yaml"}:
        if yaml is None:
            raise ValueError("YAML scenario specs require PyYAML to be installed")
        try:
            payload = yaml.safe_load(raw)
        except Exception as exc:  # pragma: no cover - parser-specific failure path
            raise ValueError(f"failed to parse YAML scenario spec: {exc}") from exc
    elif suffix == ".json":
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"failed to parse JSON scenario spec: {exc}") from exc
    else:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            if yaml is None:
                raise ValueError("scenario spec must be JSON or YAML") from None
            try:
                payload = yaml.safe_load(raw)
            except Exception as exc:  # pragma: no cover - parser-specific failure path
                raise ValueError(f"failed to parse YAML scenario spec: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError("scenario spec must decode to an object")
    return payload


def _format_validation_errors(exc: ValidationError) -> str:
    messages: list[str] = []
    for item in exc.errors():
        location = ".".join(str(part) for part in item.get("loc", ()))
        message = str(item.get("msg", "invalid scenario spec"))
        messages.append(f"{location}: {message}" if location else message)
    return "; ".join(messages) if messages else "invalid scenario spec"


def _collect_warnings(spec: ScenarioSpec) -> list[str]:
    warnings: list[str] = []
    if spec.type == "http_replay" and spec.server is not None and spec.server.mode == "external":
        warnings.append("server.mode is external; the caller must start the target service")
    if spec.type == "pytest_profile" and spec.profiler is None:
        warnings.append("profiler section is missing; default profiler assumptions will be used")
    return warnings
