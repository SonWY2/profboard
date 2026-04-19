# 02. API 명세

## 1) Health

### GET `/health`
응답:
```json
{
  "status": "ok"
}
```

---

## 2) Runs 목록

### GET `/runs`
응답:
```json
[
  {
    "run_id": "demo_base",
    "label": "demo_base",
    "created_at": "2026-04-18T10:00:00",
    "scenario": "search_smoke",
    "baseline_of": null
  }
]
```

---

## 3) Run 상세

### GET `/runs/{run_id}`
응답:
```json
{
  "meta": {...},
  "summary": {...},
  "issue_count": 6
}
```

---

## 4) Issue 조회

### GET `/runs/{run_id}/issues`
응답:
```json
[
  {
    "run_id": "demo_target",
    "issue_kind": "cpu_hotspot",
    "target_type": "function",
    "target_ref": "app/services.py::rerank_candidates",
    "score": 91.2,
    "severity": "high",
    "summary": "rerank_candidates CPU share increased"
  }
]
```

### GET `/runs/{run_id}/issues?include_annotations=true`
응답은 위의 issue 항목에 `issue_key`, `pinned`, `annotation`을 추가한 enriched shape이다.
`annotation`이 없으면 `null`이 올 수 있다.

예시:
```json
[
  {
    "run_id": "demo_target",
    "issue_kind": "cpu_hotspot",
    "target_type": "function",
    "target_ref": "app/services.py::rerank_candidates",
    "score": 91.2,
    "severity": "high",
    "summary": "rerank_candidates CPU share increased",
    "issue_key": "issue:v1:cpu_hotspot:function:encoded_ref:digest",
    "pinned": true,
    "annotation": {
      "issue_key": "issue:v1:cpu_hotspot:function:encoded_ref:digest",
      "note": "Investigate before PR merge",
      "status": "open",
      "labels": ["regression"],
      "pinned": true,
      "created_at": "2026-04-18T10:05:00+00:00",
      "updated_at": "2026-04-18T10:10:00+00:00"
    }
  }
]
```

### GET `/runs/{run_id}/issue-annotations`
응답:
```json
{
  "run_id": "demo_target",
  "annotations": [
    {
      "issue_key": "issue:v1:cpu_hotspot:function:encoded_ref:digest",
      "issue_kind": "cpu_hotspot",
      "target_type": "function",
      "target_ref": "app/services.py::rerank_candidates",
      "note": "Investigate before PR merge",
      "status": "open",
      "labels": ["regression"],
      "pinned": true,
      "created_at": "2026-04-18T10:05:00+00:00",
      "updated_at": "2026-04-18T10:10:00+00:00"
    }
  ]
}
```

### PUT `/runs/{run_id}/issues/{issue_key}/annotation`
요청:
```json
{
  "note": "Investigate before PR merge",
  "status": "open",
  "labels": ["regression"],
  "pinned": true
}
```

### DELETE `/runs/{run_id}/issues/{issue_key}/annotation`
응답:
```json
{
  "run_id": "demo_target",
  "issue_key": "issue:v1:cpu_hotspot:function:encoded_ref:digest",
  "deleted": true,
  "annotation": {...}
}
```

### POST `/runs/{run_id}/issues/{issue_key}/pin`
응답은 annotation record와 동일한 shape이다.

### DELETE `/runs/{run_id}/issues/{issue_key}/pin`
응답은 annotation record와 동일한 shape이다.

---

## 5) Code Map 조회

### GET `/runs/{run_id}/code-map`
응답:
```json
{
  "symbols": [...],
  "edges": [...],
  "symbol_metrics": [...],
  "git_diff": {
    "run_id": "demo_target",
    "base_run_id": "demo_base",
    "repo_root": "/abs/repo",
    "base_sha": "abc123",
    "head_sha": "def456",
    "computed": true,
    "reason": "target meta baseline_of",
    "changed_files": [...],
    "changed_file_paths": ["app/module.py"],
    "changed_symbol_ids": ["sym::value"],
    "changed_symbol_qualnames": ["app.module::value"],
    "changed_file_count": 1,
    "changed_symbol_count": 1
  }
}
```

메모:
- `git_diff`는 Code Map의 최근 변경 점선 테두리 표시용이다.
- `base_run_id`와 `repo_root`를 query param으로 주면 다른 기준으로도 diff를 계산할 수 있다.

### GET `/runs/{run_id}/git-diff`
응답:
```json
{
  "run_id": "demo_target",
  "base_run_id": "demo_base",
  "repo_root": "/abs/repo",
  "base_sha": "abc123",
  "head_sha": "def456",
  "computed": true,
  "reason": "target meta baseline_of",
  "changed_files": [
    {
      "path": "app/module.py",
      "status": "modified",
      "additions": 4,
      "deletions": 1,
      "previous_path": null
    }
  ],
  "changed_file_paths": ["app/module.py"],
  "changed_symbol_ids": ["sym::value"],
  "changed_symbol_qualnames": ["app.module::value"],
  "changed_file_count": 1,
  "changed_symbol_count": 1
}
```

---

## 6) Flame 데이터 조회

### GET `/runs/{run_id}/flame?profile_kind=cpu`
응답:
```json
{
  "profile_kind": "cpu",
  "samples": [
    {
      "stack": ["request:/v1/search", "search_endpoint", "search", "rerank_candidates"],
      "value": 120,
      "unit": "samples"
    }
  ]
}
```

---

## 7) Route metrics 조회

### GET `/runs/{run_id}/route-metrics`
응답:
```json
[
  {
    "route": "/v1/search",
    "method": null,
    "request_count": 5,
    "p50_ms": 41.0,
    "p95_ms": 41.0,
    "p99_ms": 41.0,
    "max_ms": 41.0,
    "cpu_pct": 100.0,
    "wall_ms": 41.0,
    "alloc_mb": 28.0,
    "sample_count": 5,
    "error_count": 0,
    "issue_count": 1,
    "hot_score": 40.79,
    "source_profiler": null,
    "scenario": null
  }
]
```

메모:
- 저장 위치는 `runs/<run_id>/normalized/route_metrics.json`이다.
- 파일이 없는 기존 run은 `profile_samples.json`와 `issues.json`에서 가능한 범위만 계산해 응답한다.

---

## 8) Artifact manifest 조회

### GET `/runs/{run_id}/artifacts/manifest`
응답:
```json
{
  "manifest_version": 1,
  "profiler": "py-spy",
  "raw_artifact_path": ".../runs/search_pyspy_001/artifacts/pyspy/profile.speedscope.json",
  "source_artifact_path": "/abs/path/profile.speedscope.json",
  "raw_metadata": {},
  "artifacts": [
    {
      "path": ".../runs/search_pyspy_001/artifacts/pyspy/profile.speedscope.json",
      "kind": "raw",
      "profiler": "py-spy",
      "role": "profile_input",
      "content_type": "application/json",
      "size_bytes": 1234
    }
  ],
  "generated_at": "2026-04-18T10:00:00+00:00",
  "normalized_files": [
    "normalized/summary.json",
    "normalized/route_metrics.json"
  ]
}
```

### POST `/runs/{run_id}/exports/markdown`
요청:
```json
{
  "base_run_id": "demo_base",
  "include_annotations": true,
  "include_unpinned_issues": true,
  "max_issues": 10
}
```

응답:
```json
{
  "run_id": "demo_target",
  "artifact_path": ".../runs/demo_target/artifacts/reports/profboard-summary.md",
  "manifest_path": ".../runs/demo_target/artifacts/manifest.json",
  "content_type": "text/markdown",
  "size_bytes": 4096,
  "generated_at": "2026-04-18T10:30:00+00:00",
  "markdown": "# ProfBoard Report: demo_target\n...",
  "base_run_id": "demo_base",
  "baseline_selection": {...},
  "compare_summary": {...},
  "issue_count": 4,
  "pinned_issue_count": 1,
  "route_metric_count": 1,
  "sections": ["run", "summary", "baseline_compare", "pinned_issues", "top_issues", "top_regressions", "route_metrics", "artifacts"]
}
```

메모:
- 기존 manifest의 `profiler`, `raw_artifact_path`, `source_artifact_path`, `raw_metadata` 키는 유지한다.
- manifest가 없는 기존 run은 기본 manifest shape와 존재하는 normalized file 목록을 반환한다.
- markdown export는 report artifact를 manifest에 추가하고, report 경로를 응답으로 돌려준다.

### POST `/runs/{run_id}/exports/pr-comment`
PR 코멘트에 붙일 짧은 markdown summary를 생성한다. `/exports/markdown`의 긴 리포트와 별도 artifact를 쓴다.

요청:
```json
{
  "base_run_id": "demo_base",
  "include_annotations": true,
  "include_unpinned_issues": true,
  "max_issues": 5,
  "max_routes": 3,
  "max_regressions": 5,
  "regression_only": true
}
```

응답:
```json
{
  "run_id": "demo_target",
  "artifact_path": ".../runs/demo_target/artifacts/reports/profboard-pr-comment.md",
  "manifest_path": ".../runs/demo_target/artifacts/manifest.json",
  "content_type": "text/markdown",
  "size_bytes": 2048,
  "generated_at": "2026-04-18T10:30:00+00:00",
  "markdown": "## ProfBoard: demo_target\n...",
  "base_run_id": "demo_base",
  "baseline_selection": {...},
  "compare_summary": {...},
  "issue_count": 4,
  "pinned_issue_count": 1,
  "route_metric_count": 1,
  "sections": ["run", "summary", "baseline_compare", "top_regressions", "top_issues", "route_metrics"]
}
```

메모:
- report artifact는 `artifacts/reports/profboard-pr-comment.md`에 저장한다.
- manifest에는 `kind=report`, `role=pr_comment_export`, `content_type=text/markdown` entry를 추가한다.
- request의 `max_routes`는 표시할 route metric 수, `max_regressions`는 compare regression 수를 제한한다.
- baseline이 선택되지 않아도 200을 반환한다. 이때 `compare_summary`는 `null`이고, `sections`와 markdown body에서 `baseline_compare`, `top_regressions`를 생략한다.

---

## 9) Baseline 선택

### GET `/baselines/select?target_run_id=demo_target`
응답:
```json
{
  "target_run_id": "demo_target",
  "base_run_id": "demo_base",
  "baseline_selection": "auto",
  "baseline_reason": "matched most recent older run with same scenario and compatible target",
  "selected": true,
  "selected_by": "scenario_target",
  "source": "same_scenario_compatible_target",
  "reason": "matched most recent older run with same scenario and compatible target",
  "matched_fields": ["scenario", "target"],
  "candidate_run_ids": ["demo_base"],
  "candidates": [
    {
      "run_id": "demo_base",
      "created_at": "2026-04-18T10:00:00",
      "scenario": "search_smoke",
      "target": "uvicorn examples.fastapi_app.app.main:app",
      "baseline_of": null
    }
  ]
}
```

메모:
- 명시적 `base_run_id`가 있으면 항상 우선한다.
- `base_run_id`가 없으면 `baseline_of`, 같은 `scenario`/`target`의 이전 run, `PROFBOARD_DEFAULT_BASELINE`, 최신 이전 run 순서로 선택한다.
- 저장 구조는 바꾸지 않고 기존 `meta.json` 필드만 사용한다.

---

## 10) Compare

### GET `/compare?base_run_id=demo_base&target_run_id=demo_target`
`base_run_id`는 선택값이다. 생략하면 baseline 선택 규칙으로 기준 run을 찾는다.

응답:
```json
{
  "base_run_id": "demo_base",
  "target_run_id": "demo_target",
  "baseline_selection": {
    "target_run_id": "demo_target",
    "base_run_id": "demo_base",
    "baseline_selection": "explicit",
    "baseline_reason": "explicit base_run_id provided",
    "selected": true,
    "selected_by": "explicit",
    "source": "explicit_base_run_id",
    "reason": "explicit base_run_id provided",
    "matched_fields": ["base_run_id"],
    "candidate_run_ids": ["demo_base"],
    "candidates": [
      {
        "run_id": "demo_base",
        "created_at": "2026-04-18T10:00:00",
        "scenario": "search_smoke",
        "target": "uvicorn examples.fastapi_app.app.main:app",
        "baseline_of": null
      }
    ]
  },
  "summary": {
    "cpu_total_delta_pct": 18.2,
    "alloc_peak_delta_mb": 96.0,
    "p95_delta_ms": 42.0
  },
  "symbol_deltas": [...],
  "issue_deltas": [...]
}
```

메모:
- `issue_deltas`는 `issue_key`, `issue_kind`, `target_type`, `target_ref`, `base_score`, `target_score`, `score_delta`를 포함한다.
- `baseline_selection`이 unresolved이면 `404`를 반환한다.

---

## 11) Scenario 실행

### POST `/scenario-groups/run`

Scenario spec file을 읽어 `http_replay` 또는 `pytest_profile` scenario를 반복 실행하고 aggregate run을 생성한다.

요청:
```json
{
  "scenario_path": "/abs/path/to/project/.profboard/scenarios/api_smoke.yml",
  "base_run_id": null
}
```

응답:
```json
{
  "group_id": "api_smoke_20260419_120000_ab12",
  "scenario_id": "api_smoke",
  "scenario_type": "http_replay",
  "aggregate_run_id": "api_smoke_aggregate_20260419_120000_ab12",
  "child_run_count": 10,
  "representative_run_id": "api_smoke_20260419_120000_ab12_006",
  "outlier_run_ids": [],
  "baseline_run_id": "api_smoke_aggregate_20260418_100000_cd34",
  "stability": "stable",
  "regression_count": 1,
  "artifact_paths": [
    ".../runs/api_smoke_aggregate_20260419_120000_ab12/artifacts/scenario_group.json",
    ".../runs/api_smoke_aggregate_20260419_120000_ab12/artifacts/manifest.json"
  ]
}
```

메모:
- v1 실행 지원 범위는 `http_replay`와 `pytest_profile`이다.
- `run.repeats` 값만큼 child run을 만들며, 각 child run은 scenario type에 맞는 runner를 `repeat=1`로 재사용한다.
- aggregate run은 일반 run과 같은 `runs/<run_id>/meta.json` 및 `runs/<run_id>/normalized/*` 계약을 가진다.
- `http_replay` aggregate run은 `normalized/route_metrics.json`, `normalized/summary.json`, `normalized/issues.json`, `artifacts/scenario_group.json`, `artifacts/manifest.json`을 저장한다.
- `pytest_profile` aggregate run은 `normalized/symbol_metrics.json`, `normalized/summary.json`, `normalized/issues.json`, `artifacts/scenario_group.json`, `artifacts/manifest.json`을 저장한다.
- `base_run_id`가 있으면 aggregate run의 `baseline_of`에 사용한다.
- `base_run_id`가 없고 scenario spec의 baseline policy가 `none`이 아니면 같은 `scenario_id`의 이전 aggregate run을 찾을 때만 `baseline_of`를 자동 설정한다. `latest_successful_same_target`은 target도 같아야 한다.

### GET `/scenario-groups/{group_id}`

aggregate run에 저장된 `artifacts/scenario_group.json` 내용을 반환한다.

응답:
```json
{
  "group_id": "api_smoke_20260419_120000_ab12",
  "scenario_id": "api_smoke",
  "scenario_type": "http_replay",
  "child_run_ids": ["api_smoke_20260419_120000_ab12_001"],
  "aggregate_run_id": "api_smoke_aggregate_20260419_120000_ab12",
  "representative_run_id": "api_smoke_20260419_120000_ab12_001",
  "outlier_run_ids": [],
  "stability": "insufficient_samples",
  "baseline_run_id": null
}
```

### POST `/scenario-groups/{group_id}/aggregate`

같은 group의 child run을 다시 읽어 aggregate run을 재계산한다. aggregate 알고리즘, outlier policy, 또는 child run 메타를 바꾼 뒤 다시 요약할 때 사용한다.

### POST `/scenarios/replay`
요청:
```json
{
  "base_url": "http://127.0.0.1:8000",
  "run_id": "search_replay_001",
  "label": "search replay",
  "scenario": "search_smoke",
  "target": "uvicorn examples.fastapi_app.app.main:app",
  "base_run_id": "demo_base",
  "repeat": 4,
  "timeout_seconds": 10,
  "requests": [
    {
      "method": "GET",
      "path": "/v1/search?q=test",
      "route": "/v1/search",
      "headers": {},
      "json": null,
      "body": null
    }
  ]
}
```

응답:
```json
{
  "run_id": "search_replay_001",
  "status": "created",
  "baseline_run_id": "demo_base",
  "request_count": 1,
  "attempt_count": 4,
  "route_metric_count": 1,
  "issue_count": 1,
  "artifact_paths": [
    ".../runs/search_replay_001/artifacts/scenario/requests.jsonl",
    ".../runs/search_replay_001/artifacts/scenario/responses.jsonl",
    ".../runs/search_replay_001/artifacts/manifest.json"
  ]
}
```

메모:
- `repeat`는 request list 전체를 순서대로 반복한다.
- `base_run_id`가 있으면 replay 결과를 baseline run과 비교해 route regression issue를 추가한다.
- `requests.jsonl`와 `responses.jsonl`을 raw artifact로 보존하고, `normalized/route_metrics.json`도 함께 저장한다.
- 각 request는 선택적으로 `route`를 가질 수 있다. `route`는 canonical route label이며 query string은 route key에서 제외한다.
- live app가 `X-ProfBoard-Route` 응답 헤더를 내보내면 scenario runner가 그 값을 canonical route label로 사용한다.

---

### POST `/scenario-specs/validate`

타깃 프로젝트의 scenario file을 읽어 구조와 필수 필드를 검증한다.

요청:
```json
{
  "scenario_path": "/abs/path/to/project/.profboard/scenarios/api_smoke.yml"
}
```

응답:
```json
{
  "valid": true,
  "scenario_path": "/abs/path/to/project/.profboard/scenarios/api_smoke.yml",
  "resolved_path": "/abs/path/to/project/.profboard/scenarios/api_smoke.yml",
  "scenario_id": "api_smoke",
  "scenario_type": "http_replay",
  "version": 1,
  "request_count": 1,
  "warnings": []
}
```

메모:
- `scenario_path`는 absolute path여야 한다.
- 잘못된 파일, 잘못된 type, 필수 섹션 누락은 `valid=false`와 `errors`로 반환한다.
- YAML은 `PyYAML`로 파싱하고, JSON도 허용한다.

---

## 12) 정적 분석 실행

### POST `/analyze/static`

요청:
```json
{
  "module_path": "examples/fastapi_app",
  "run_id": "example_static_run"
}
```

응답:
```json
{
  "run_id": "example_static_run",
  "status": "created",
  "symbol_count": 14,
  "edge_count": 11,
  "issue_count": 4
}
```

---

## 13) Demo 데이터 생성

### POST `/runs/demo`
요청:
```json
{
  "overwrite": true
}
```

응답:
```json
{
  "created": ["demo_base", "demo_target"]
}
```

---

## 14) Profiler adapter 목록

### GET `/profiles/adapters`
응답:
```json
[
  {"name": "py-spy", "supports_attach": true},
  {"name": "austin", "supports_attach": true},
  {"name": "pyinstrument", "supports_attach": false},
  {"name": "viztracer", "supports_attach": true},
  {"name": "scalene", "supports_attach": false},
  {"name": "memray", "supports_attach": false}
]
```

메모:
- Pyroscope는 기본 응답에 포함하지 않는다.
- `PROFBOARD_ENABLE_PYROSCOPE=1`일 때만 다음 descriptor가 추가된다.
  - 이 descriptor는 additive이며 기존 기본 응답 shape를 깨지 않는다.
```json
{
  "name": "pyroscope",
  "supports_attach": false,
  "supports_ingest": true,
  "backend_kind": "remote_profile_store",
  "optional": true,
  "configured": true
}
```

---

## 15) Profiler artifact ingest

### POST `/profiles/ingest`
요청:
```json
{
  "profiler": "py-spy",
  "artifact_path": "/abs/path/profile.speedscope.json",
  "run_id": "search_pyspy_001",
  "label": "search py-spy capture",
  "scenario": "search_smoke",
  "target": "pid:12345",
  "route": "/v1/search",
  "method": "GET"
}
```

응답:
```json
{
  "run_id": "search_pyspy_001",
  "status": "created",
  "profiler": "py-spy",
  "artifact_path": ".../runs/search_pyspy_001/artifacts/pyspy/profile.speedscope.json",
  "symbol_count": 4,
  "line_metric_count": 0,
  "sample_count": 120,
  "issue_count": 2
}
```

메모:
- raw artifact는 `runs/<run_id>/artifacts/<profiler>/` 아래에 보존한다.
- normalized 결과는 기존 `runs/<run_id>/normalized/*` 계약으로 저장한다.
- `normalized/route_metrics.json`와 versioned `artifacts/manifest.json`을 함께 저장한다.
- `route`와 `method`는 선택 필드이며, 요청 단위 context를 알고 있을 때만 보낸다.
- `route` 또는 `method`가 있으면 raw artifact나 adapter가 route 정보를 제공하지 않은 sample에만 fallback route metadata로 적용한다.
- 이 context는 `/profiles/ingest` 요청에 한정되며 raw artifact metadata 또는 `raw_metadata`가 아니다.
- Memray `.bin`은 직접 ingest하지 않고 `memray stats --json`으로 export한 JSON을 ingest한다.

---

## 16) Memray profile runner

### POST `/profiles/memray/run`
`memray run`으로 Python target을 실행하고, 생성된 capture에서 `memray stats --json`을 만든 뒤 stats JSON을 기존 Memray adapter로 ingest한다. 요청의 `generate_flamegraph`가 `true`이면 `memray flamegraph` HTML도 생성해 manifest에 함께 기록한다.

요청:
```json
{
  "command": "python -m pytest -q tests/test_suite.py",
  "project_root": "/abs/project",
  "cwd": "/abs/project/tests",
  "run_id": "alloc_memray_001",
  "label": "allocation smoke",
  "scenario": "alloc_smoke",
  "target": "pytest -q tests/test_suite.py",
  "generate_flamegraph": true
}
```

응답:
```json
{
  "run_id": "alloc_memray_001",
  "status": "created",
  "profiler": "memray",
  "artifact_path": ".../runs/alloc_memray_001/artifacts/memray/memray.stats.json",
  "capture_path": ".../runs/alloc_memray_001/artifacts/memray/memray.bin",
  "flamegraph_path": ".../runs/alloc_memray_001/artifacts/memray/flamegraph.html",
  "manifest_path": ".../runs/alloc_memray_001/artifacts/manifest.json",
  "returncode": 0,
  "stdout": "",
  "stderr": ""
}
```

메모:
- `project_root`는 `cwd`가 상대 경로일 때 기준점으로 쓰인다.
- `project_root`를 생략하면 현재 작업 디렉터리 `.`를 기준점으로 사용한다.
- `generate_flamegraph=false`이면 `memray flamegraph` 단계와 manifest entry를 생략한다.
- `command`는 shell을 거치지 않고 `shlex.split` 후 `memray run` 옵션 뒤에 붙는 Python target argv로 해석한다.
- `route` 또는 `method`가 있으면 stats adapter가 route 정보를 제공하지 않은 sample에만 fallback route metadata로 적용한다.
- manifest는 `capture`, `profile_input`(stats JSON), `flamegraph` 역할을 함께 기록한다.
- 성공 시 `runs/<run_id>/artifacts/memray/memray.bin`, `memray.stats.json`, optional `flamegraph.html`을 보존한다.
- manifest는 기존 ingest 계약에 맞춰 `raw_artifact_path`와 `source_artifact_path`를 adapter parse input인 `memray.stats.json`으로 기록한다.
- raw capture인 `memray.bin`은 artifact entry `role=capture`로 보존한다.
- manifest artifact roles는 `capture`, `profile_input`, optional `flamegraph`, `normalized/*`를 포함한다.
- subprocess returncode가 0이 아니거나 expected artifact가 생성되지 않으면 `400`을 반환하며 normalized run은 생성하지 않는다.

---

## 17) CI artifact import

### POST `/ci/import`
요청:
```json
{
  "source_kind": "zip",
  "source_path": "/abs/path/profboard-run.zip",
  "run_id": "ci_search_001",
  "label": "CI search profile",
  "scenario": "search_smoke",
  "target": "github-actions",
  "git_sha": "abc123",
  "git_branch": "main",
  "overwrite": false
}
```

응답:
```json
{
  "run_id": "ci_search_001",
  "status": "imported",
  "source_kind": "zip",
  "source_path": "/abs/path/profboard-run.zip",
  "imported_path": ".../runs/ci_search_001",
  "manifest_path": ".../runs/ci_search_001/artifacts/manifest.json",
  "file_count": 12,
  "warnings": []
}
```

메모:
- 지원하는 `source_kind`는 `directory`, `zip`, `tar`이며 `tar.gz`와 `tgz`는 `tar`로 보낸다.
- importer는 source 내부에서 `meta.json`을 찾아 run root를 결정하고, 해당 run tree 전체를 `runs/<run_id>/`로 복사한다.
- archive import는 path traversal과 archive symlink/hardlink entry를 거부한다.
- `normalized/*`와 `artifacts/*`는 있으면 보존하고, 없으면 경고와 함께 import한다.
- `artifacts/manifest.json`이 있으면 그대로 보존한다. 없으면 imported normalized/artifact 파일 목록으로 manifest를 생성한다.
- `overwrite`가 `false`이고 대상 run이 이미 있으면 `400`을 반환한다.
- override 가능 필드: `run_id`, `label`, `scenario`, `target`, `baseline_of`, `repo_root`, `git_sha`, `git_branch`, `git_ref`, `git_base_sha`, `git_head_sha`, `tools_used`, `overwrite`.

---

## 18) Watch mode

### POST `/watch/start`
요청:
```json
{
  "paths": ["/abs/project"],
  "module_path": "/abs/project",
  "action": "static",
  "ignore_globs": ["*.tmp"],
  "debounce_seconds": 0,
  "label": "watch demo"
}
```

응답:
```json
{
  "watch_id": "watch_ab12cd34",
  "status": "active",
  "action": "static",
  "paths": ["/abs/project"],
  "module_path": "/abs/project",
  "ignore_globs": ["*.tmp"],
  "debounce_seconds": 0,
  "label": "watch demo",
  "scenario_request": null,
  "created_at": "2026-04-18T10:00:00+00:00",
  "updated_at": "2026-04-18T10:00:00+00:00",
  "last_scan_at": null,
  "last_trigger_at": null,
  "last_changed_paths": [],
  "generated_run_ids": [],
  "scan_count": 0,
  "trigger_count": 0,
  "last_error": null,
  "scan_result": null
}
```

### GET `/watch/{watch_id}`
Watch session 상태를 조회한다.

### POST `/watch/{watch_id}/scan`
scan/poll 요청이다. 파일 변경이 있고 debounce 조건이 충족되면 run을 생성한다.

응답 `scan_result` 예시:
```json
{
  "changed": true,
  "triggered": true,
  "changed_paths": ["/abs/project/app.py"],
  "generated_run_ids": ["watch_ab12cd34_static_ef56"],
  "trigger_actions": ["static"],
  "reason": "triggered",
  "scanned_at": "2026-04-18T10:00:01+00:00"
}
```

### POST `/watch/{watch_id}/stop`
Watch session을 종료한다. sessions는 `runs/.sessions/watch/`에 저장되며 `list_runs`에 노출되지 않는다.

메모:
- `action`이 `scenario` 또는 `both`일 때는 `/scenarios/replay`와 같은 shape의 `scenario_request`를 함께 보낼 수 있다.
- 이 MVP는 background daemon이 아니라 명시적 `scan` 호출로 동작한다.

---

## 19) Live attach session

### POST `/profiles/attach`
요청:
```json
{
  "profiler": "py-spy",
  "pid": 12345,
  "run_id": "search_live_001",
  "duration_seconds": 30,
  "execute": true,
  "route": "/v1/search",
  "method": "GET"
}
```

응답:
```json
{
  "session_id": "...",
  "run_id": "search_live_001",
  "profiler": "py-spy",
  "pid": 12345,
  "status": "running",
  "command": ["py-spy", "record", "--pid", "12345", "--format", "speedscope", "--duration", "30", "-o", "..."],
  "artifact_path": ".../runs/search_live_001/artifacts/pyspy/profile.speedscope.json"
}
```

### GET `/profiles/sessions/{session_id}`
세션 상태를 조회한다. 완료되면 artifact ingest까지 수행되어 run이 생성된다.

### POST `/profiles/sessions/{session_id}/stop`
실행 중인 profiler subprocess를 종료하고 세션 상태를 `stopped`로 저장한다.

메모:
- `route`와 `method`는 선택 필드이며, attach가 한 요청 또는 한 route 구간을 대상으로 실행될 때만 보낸다.
- `route` 또는 `method`가 있으면 profiler artifact에서 route 정보를 얻지 못한 sample에만 fallback route metadata로 적용한다.
- 이 context는 `/profiles/attach` 요청에 한정되며 raw artifact metadata 또는 `raw_metadata`가 아니다.
