from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from backend.app.utils.route_labels import normalize_route_label


class RunMeta(BaseModel):
    run_id: str
    label: str
    created_at: str
    scenario: str | None = None
    scenario_id: str | None = None
    scenario_type: str | None = None
    scenario_path: str | None = None
    target: str | None = None
    git_sha: str | None = None
    baseline_of: str | None = None
    repo_root: str | None = None
    git_branch: str | None = None
    git_ref: str | None = None
    git_base_sha: str | None = None
    git_head_sha: str | None = None
    group_id: str | None = None
    run_role: Literal["single", "child", "warmup", "aggregate"] | None = None
    run_status: str | None = None
    aggregate_of: list[str] = Field(default_factory=list)
    representative_run_id: str | None = None
    outlier_run_ids: list[str] = Field(default_factory=list)
    stability: Literal["stable", "noisy", "insufficient_samples", "failed"] | None = None
    tools_used: list[str] = Field(default_factory=list)


class Symbol(BaseModel):
    symbol_id: str
    name: str
    qualname: str
    file_path: str
    kind: Literal["module", "function", "route", "class", "method"]
    start_line: int = 1
    end_line: int = 1
    tags: list[str] = Field(default_factory=list)


class Edge(BaseModel):
    src_symbol_id: str
    dst_symbol_id: str
    edge_kind: Literal["import", "static_call", "route_to_handler", "contains"]


class SymbolMetric(BaseModel):
    symbol_id: str
    cpu_pct: float = 0.0
    wall_ms: float = 0.0
    alloc_mb: float = 0.0
    invocations: int = 0
    hot_score: float = 0.0


class LineMetric(BaseModel):
    file_path: str
    line_no: int
    cpu_pct: float = 0.0
    python_cpu_pct: float = 0.0
    native_cpu_pct: float = 0.0
    copy_mb_per_s: float = 0.0
    wall_ms: float = 0.0
    alloc_mb: float = 0.0
    leak_score: float = 0.0


class ProfileSample(BaseModel):
    profile_kind: Literal["cpu", "wall", "alloc"] = "cpu"
    stack: list[str]
    value: float
    unit: str = "samples"
    route: str | None = None
    method: str | None = None


class Issue(BaseModel):
    run_id: str
    issue_kind: str
    target_type: Literal["module", "function", "line", "route", "file"]
    target_ref: str
    score: float
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class IssueAnnotation(BaseModel):
    issue_key: str
    issue_kind: str | None = None
    target_type: str | None = None
    target_ref: str | None = None
    note: str = ""
    status: str = "open"
    labels: list[str] = Field(default_factory=list)
    pinned: bool = False
    created_at: str | None = None
    updated_at: str | None = None


class AnnotatedIssue(Issue):
    issue_key: str
    pinned: bool = False
    annotation: IssueAnnotation | None = None


class RunSummary(BaseModel):
    cpu_total_pct: float = 0.0
    peak_alloc_mb: float = 0.0
    p95_ms: float = 0.0
    total_issues: int = 0


class RouteMetric(BaseModel):
    route: str
    method: str | None = None
    request_count: int = 0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    max_ms: float = 0.0
    cpu_pct: float = 0.0
    wall_ms: float = 0.0
    alloc_mb: float = 0.0
    sample_count: int = 0
    error_count: int = 0
    issue_count: int = 0
    hot_score: float = 0.0
    source_profiler: str | None = None
    scenario: str | None = None


class GitChangedFile(BaseModel):
    path: str
    status: Literal["added", "modified", "deleted", "renamed", "copied", "typechange", "unknown"] = "unknown"
    additions: int = 0
    deletions: int = 0
    previous_path: str | None = None


class GitDiffSummary(BaseModel):
    run_id: str
    base_run_id: str | None = None
    repo_root: str | None = None
    base_sha: str | None = None
    head_sha: str | None = None
    computed: bool = False
    reason: str = ""
    changed_files: list[GitChangedFile] = Field(default_factory=list)
    changed_file_paths: list[str] = Field(default_factory=list)
    changed_symbol_ids: list[str] = Field(default_factory=list)
    changed_symbol_qualnames: list[str] = Field(default_factory=list)
    changed_file_count: int = 0
    changed_symbol_count: int = 0


class CompareResponse(BaseModel):
    base_run_id: str
    target_run_id: str
    baseline_selection: BaselineSelection | None = None
    summary: dict[str, float]
    symbol_deltas: list[dict[str, Any]]
    issue_deltas: list[dict[str, Any]]


class MarkdownExportResponse(BaseModel):
    run_id: str
    artifact_path: str
    manifest_path: str | None = None
    content_type: str = "text/markdown"
    size_bytes: int = 0
    generated_at: str | None = None
    markdown: str
    base_run_id: str | None = None
    baseline_selection: BaselineSelection | None = None
    compare_summary: dict[str, float] | None = None
    issue_count: int = 0
    pinned_issue_count: int = 0
    route_metric_count: int = 0
    sections: list[str] = Field(default_factory=list)


class PrCommentExportResponse(MarkdownExportResponse):
    pass


class BaselineSelection(BaseModel):
    target_run_id: str
    base_run_id: str | None = None
    baseline_selection: Literal["explicit", "auto", "unresolved"] = "unresolved"
    baseline_reason: str = ""
    selected: bool = False
    selected_by: Literal["explicit", "target_baseline_of", "scenario_target", "default_baseline", "latest_older", "none"] = "none"
    source: str = "none"
    reason: str = ""
    matched_fields: list[str] = Field(default_factory=list)
    candidate_run_ids: list[str] = Field(default_factory=list)
    candidates: list[dict[str, Any]] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        if self.source == "none":
            self.source = _baseline_source(self.selected_by)


def _baseline_source(selected_by: str) -> str:
    if selected_by == "explicit":
        return "explicit_base_run_id"
    if selected_by == "target_baseline_of":
        return "target_meta.baseline_of"
    if selected_by == "scenario_target":
        return "same_scenario_compatible_target"
    if selected_by == "default_baseline":
        return "default_baseline"
    if selected_by == "latest_older":
        return "latest_older_run"
    return "none"


class ArtifactManifestEntry(BaseModel):
    path: str
    kind: Literal["raw", "normalized", "derived", "report", "other"] = "other"
    profiler: str | None = None
    role: str | None = None
    content_type: str | None = None
    size_bytes: int | None = None


class ArtifactManifest(BaseModel):
    manifest_version: int = 1
    profiler: str | None = None
    raw_artifact_path: str | None = None
    source_artifact_path: str | None = None
    raw_metadata: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[ArtifactManifestEntry] = Field(default_factory=list)
    generated_at: str | None = None
    normalized_files: list[str] = Field(default_factory=list)


class StaticAnalyzeRequest(BaseModel):
    module_path: str
    run_id: str | None = None


class ScenarioGroupRunRequest(BaseModel):
    scenario_path: str
    base_run_id: str | None = None


class ScenarioGroupRunResponse(BaseModel):
    status: str = "created"
    group_id: str
    scenario_id: str
    scenario_type: str
    aggregate_run_id: str
    child_run_ids: list[str] = Field(default_factory=list)
    child_run_count: int
    representative_run_id: str | None = None
    outlier_run_ids: list[str] = Field(default_factory=list)
    baseline_run_id: str | None = None
    baseline_selection: BaselineSelection | None = None
    stability: Literal["stable", "noisy", "insufficient_samples", "failed"] = "insufficient_samples"
    regression_count: int = 0
    artifact_paths: list[str] = Field(default_factory=list)


class DemoCreateRequest(BaseModel):
    overwrite: bool = True


class ProfileIngestRequest(BaseModel):
    profiler: str
    artifact_path: str
    run_id: str | None = None
    label: str | None = None
    scenario: str | None = None
    target: str | None = None
    route: str | None = None
    method: str | None = None


class CIImportRequest(BaseModel):
    source_kind: Literal["directory", "zip", "tar"]
    source_path: str
    run_id: str | None = None
    label: str | None = None
    scenario: str | None = None
    target: str | None = None
    baseline_of: str | None = None
    repo_root: str | None = None
    git_sha: str | None = None
    git_branch: str | None = None
    git_ref: str | None = None
    git_base_sha: str | None = None
    git_head_sha: str | None = None
    tools_used: list[str] | None = None
    overwrite: bool = False


class CIImportResponse(BaseModel):
    run_id: str
    status: Literal["created", "updated", "imported"]
    source_kind: Literal["directory", "zip", "tar"]
    source_path: str
    imported_path: str
    manifest_path: str
    file_count: int
    warnings: list[str] = Field(default_factory=list)


class IssueAnnotationUpdateRequest(BaseModel):
    note: str = ""
    status: str = "open"
    labels: list[str] = Field(default_factory=list)
    pinned: bool | None = None


class MarkdownExportRequest(BaseModel):
    base_run_id: str | None = None
    include_annotations: bool = True
    include_unpinned_issues: bool = True
    max_issues: int = Field(default=10, ge=1, le=100)


class PrCommentExportRequest(BaseModel):
    model_config = {"populate_by_name": True}

    base_run_id: str | None = None
    include_annotations: bool = True
    include_unpinned_issues: bool = True
    max_issues: int = Field(default=5, ge=1, le=20)
    max_routes: int = Field(default=3, ge=1, le=20)
    max_regressions: int = Field(default=5, ge=1, le=20)
    regression_only: bool = True

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_max_route_metrics(cls, data: Any) -> Any:
        if isinstance(data, dict) and "max_routes" not in data and "max_route_metrics" in data:
            return {**data, "max_routes": data["max_route_metrics"]}
        return data


class ScenarioRequestStep(BaseModel):
    model_config = {"populate_by_name": True}

    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"] = "GET"
    path: str
    route: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    json_body: Any | None = Field(default=None, alias="json")
    body: str | None = None

    @field_validator("route", mode="before")
    @classmethod
    def _normalize_route(cls, value: Any) -> Any:
        return normalize_route_label(value)


class ScenarioRunRequest(BaseModel):
    base_url: str
    requests: list[ScenarioRequestStep] = Field(min_length=1)
    repeat: int = Field(default=1, ge=1, le=100)
    timeout_seconds: int = Field(default=10, ge=1, le=300)
    run_id: str | None = None
    label: str | None = None
    scenario: str | None = None
    target: str | None = None
    base_run_id: str | None = None


class LiveAttachRequest(BaseModel):
    profiler: str = "py-spy"
    pid: int
    run_id: str | None = None
    label: str | None = None
    scenario: str | None = None
    route: str | None = None
    method: str | None = None
    duration_seconds: int = Field(default=30, ge=1, le=3600)
    execute: bool = True


class LiveAttachSession(BaseModel):
    session_id: str
    run_id: str
    profiler: str
    pid: int
    status: Literal["planned", "running", "completed", "failed", "stopped"]
    command: list[str]
    artifact_path: str
    route: str | None = None
    method: str | None = None
    started_at: str | None = None
    stopped_at: str | None = None
    returncode: int | None = None
    error: str | None = None


class MemrayRunRequest(BaseModel):
    model_config = {"populate_by_name": True}

    command: str | list[str]
    project_root: str | None = None
    cwd: str | None = None
    run_id: str | None = None
    label: str | None = None
    scenario: str | None = None
    target: str | None = None
    route: str | None = None
    method: str | None = None
    generate_flamegraph: bool = True
    flamegraph: bool | None = None
    native: bool = False
    follow_fork: bool = False
    trace_python_allocators: bool = False

    @model_validator(mode="before")
    @classmethod
    def _accept_flamegraph_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and "generate_flamegraph" not in data and "flamegraph" in data:
            return {**data, "generate_flamegraph": data["flamegraph"]}
        return data


class MemrayRunResponse(BaseModel):
    run_id: str
    status: Literal["created", "failed"] = "created"
    profiler: Literal["memray"] = "memray"
    artifact_path: str
    capture_path: str
    stats_path: str | None = None
    flamegraph_path: str | None = None
    manifest_path: str
    command: list[str] = Field(default_factory=list)
    stats_command: list[str] = Field(default_factory=list)
    flamegraph_command: list[str] | None = None
    symbol_count: int = 0
    line_metric_count: int = 0
    sample_count: int = 0
    issue_count: int = 0
    returncode: int = 0
    stats_returncode: int = 0
    flamegraph_returncode: int | None = None
    stdout: str = ""
    stderr: str = ""


class WatchStartRequest(BaseModel):
    watch_id: str | None = None
    paths: list[str] = Field(default_factory=list)
    module_path: str | None = None
    ignore_globs: list[str] = Field(default_factory=list)
    debounce_seconds: int = Field(default=0, ge=0, le=3600)
    action: Literal["static", "scenario", "both"] = "static"
    label: str | None = None
    scenario_request: ScenarioRunRequest | None = None


class WatchScanResult(BaseModel):
    changed: bool = False
    triggered: bool = False
    changed_paths: list[str] = Field(default_factory=list)
    generated_run_ids: list[str] = Field(default_factory=list)
    trigger_actions: list[str] = Field(default_factory=list)
    reason: str = ""
    scanned_at: str | None = None


class WatchSession(BaseModel):
    watch_id: str
    status: Literal["active", "stopped", "failed"]
    action: Literal["static", "scenario", "both"]
    paths: list[str] = Field(default_factory=list)
    module_path: str | None = None
    ignore_globs: list[str] = Field(default_factory=list)
    debounce_seconds: int = 0
    label: str | None = None
    scenario_request: ScenarioRunRequest | None = None
    created_at: str | None = None
    updated_at: str | None = None
    last_scan_at: str | None = None
    last_trigger_at: str | None = None
    last_changed_paths: list[str] = Field(default_factory=list)
    generated_run_ids: list[str] = Field(default_factory=list)
    scan_count: int = 0
    trigger_count: int = 0
    last_error: str | None = None
    scan_result: WatchScanResult | None = None
