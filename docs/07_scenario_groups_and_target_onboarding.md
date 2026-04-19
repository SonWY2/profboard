# 07. Scenario Groups and Target Onboarding Design

## 목적

ProfBoard MVP를 "사용자가 수동으로 run을 만들고 고르는 대시보드"에서
"타깃 프로젝트의 테스트/API 실행 환경을 발견하고, 반복 실행/집계/비교까지 자동화하는 분석 워크플로우"로 확장한다.

이 설계의 핵심 목표는 다음과 같다.

- 타깃 프로젝트의 테스트/API 분석을 파일 기반 scenario로 표현한다.
- 같은 scenario를 여러 번 실행한 결과를 run group으로 묶는다.
- 사람이 대표 run을 고르지 않아도 ProfBoard가 aggregate run을 만든다.
- 같은 scenario의 이전 aggregate를 자동 baseline으로 선택한다.
- 처음 보는 프로젝트에서도 target onboarding skill이 API/테스트/환경 후보를 찾아 scenario 파일을 생성한다.

---

## 문제 정의

현재 ProfBoard는 다음 작업을 사용자에게 요구한다.

```text
1. 타깃 프로젝트 실행 환경을 직접 파악한다.
2. 테스트 또는 API 호출을 직접 반복 실행한다.
3. 생성된 profiler artifact 또는 replay 결과를 직접 ingest한다.
4. 여러 run 중 대표 run을 직접 고른다.
5. baseline run을 직접 선택해서 compare한다.
```

이 방식은 분석 엔진은 동작하지만 반복성과 사용성이 낮다. 특히 API 호출에는 테스트 DB, seed data, mock auth, 서버 healthcheck, env 설정이 필요할 수 있어 처음 보는 개발자가 안정적인 분석 환경을 만들기 어렵다.

---

## 제품 원칙

### 1. 자동 탐색 결과는 파일로 남긴다

skill이나 analyzer가 추론한 실행 명령, route, env, setup command는 `.profboard/` 아래에 명시적으로 저장한다. 사용자는 실행 전에 내용을 검토할 수 있어야 한다.

### 2. secrets는 복사하지 않는다

`.env`, credential, token은 자동으로 scenario 파일에 쓰지 않는다. 필요한 값은 env var 이름만 참조하거나 `.env.example` 기반 placeholder로 남긴다.

### 3. 실행 환경은 재현 가능해야 한다

DB reset, seed, server command, healthcheck, repeat count, timeout은 scenario spec에 포함한다.

### 4. noisy 결과를 regression으로 단정하지 않는다

반복 실행 결과의 변동성이 크면 `stability=noisy`로 표시하고 regression issue는 낮은 confidence 또는 advisory로 처리한다.

### 5. aggregate run은 기존 run 계약과 호환한다

aggregate run도 `runs/<run_id>/meta.json`과 `runs/<run_id>/normalized/*`를 가진 일반 run처럼 조회되어야 한다. 기존 compare/export/UI 경로를 최대한 재사용한다.

---

## 핵심 개념

### Scenario Spec

타깃 프로젝트에서 실행할 분석 작업을 정의한 YAML 또는 JSON 파일이다.

예:

```text
.profboard/scenarios/api_smoke.yml
.profboard/scenarios/pytest_profile.yml
```

### Child Run

같은 scenario를 반복 실행할 때 생성되는 개별 run이다.

예:

```text
search_api_20260419_120000_001
search_api_20260419_120000_002
```

### Run Group

같은 scenario 실행에서 생성된 child run 묶음이다.

### Aggregate Run

child run들을 통계적으로 요약한 대표 run이다. UI와 compare의 기본 대상은 child run이 아니라 aggregate run이다.

### Target Onboarding Skill

타깃 프로젝트 안에서 실행되어 API route, 테스트 명령, 서버 실행 방법, DB/setup 후보를 찾고 `.profboard/` 파일을 생성하는 skill이다.

---

## 저장 구조

기존 `runs/<run_id>/` 구조는 유지한다.

```text
runs/
  search_api_20260419_120000_001/
    meta.json
    normalized/
    artifacts/

  search_api_20260419_120000_002/
    meta.json
    normalized/
    artifacts/

  search_api_aggregate_20260419_120000/
    meta.json
    normalized/
      summary.json
      symbols.json
      edges.json
      symbol_metrics.json
      line_metrics.json
      route_metrics.json
      profile_samples.json
      issues.json
    artifacts/
      scenario_group.json
      manifest.json
```

`scenario_group.json` 예:

```json
{
  "group_id": "search_api_20260419_120000",
  "scenario_id": "search_api",
  "scenario_path": "/abs/project/.profboard/scenarios/api_smoke.yml",
  "scenario_type": "http_replay",
  "target": "my-service",
  "child_run_ids": [
    "search_api_20260419_120000_001",
    "search_api_20260419_120000_002"
  ],
  "aggregate_run_id": "search_api_aggregate_20260419_120000",
  "representative_run_id": "search_api_20260419_120000_002",
  "outlier_run_ids": [],
  "repeat_count": 10,
  "warmup_count": 1,
  "aggregate_strategy": "median",
  "stability": "stable",
  "baseline_run_id": "search_api_aggregate_20260418_100000",
  "created_at": "2026-04-19T12:00:00+00:00"
}
```

---

## Schema Changes

### RunMeta 확장

기존 필드는 유지하고 optional 필드를 추가한다.

```json
{
  "run_id": "search_api_aggregate_20260419_120000",
  "label": "search api aggregate",
  "created_at": "2026-04-19T12:00:00+00:00",
  "scenario": "search_smoke",
  "target": "my-service",
  "git_sha": "abc123",
  "baseline_of": "search_api_aggregate_20260418_100000",
  "repo_root": "/abs/project",
  "git_branch": "feature/search",
  "tools_used": ["scenario_group_runner"],
  "scenario_id": "search_api",
  "scenario_type": "http_replay",
  "group_id": "search_api_20260419_120000",
  "run_role": "aggregate",
  "aggregate_of": [
    "search_api_20260419_120000_001",
    "search_api_20260419_120000_002"
  ],
  "representative_run_id": "search_api_20260419_120000_002",
  "stability": "stable"
}
```

`run_role` 값:

```text
single      기존 단일 run 또는 명시되지 않은 기본값
child       run group 내부 개별 반복 실행
aggregate   run group 대표/집계 run
```

### ArtifactManifest 확장

aggregate run의 manifest는 group artifact를 포함한다.

```json
{
  "manifest_version": 1,
  "profiler": "scenario_group_runner",
  "raw_artifact_path": ".../artifacts/scenario_group.json",
  "raw_metadata": {
    "group_id": "search_api_20260419_120000",
    "scenario_id": "search_api",
    "repeat_count": 10,
    "warmup_count": 1,
    "aggregate_strategy": "median",
    "stability": "stable"
  },
  "artifacts": [
    {
      "path": ".../artifacts/scenario_group.json",
      "kind": "raw",
      "profiler": "scenario_group_runner",
      "role": "scenario_group",
      "content_type": "application/json",
      "size_bytes": 2048
    }
  ],
  "normalized_files": [
    "normalized/summary.json",
    "normalized/route_metrics.json",
    "normalized/issues.json"
  ]
}
```

---

## Scenario Spec v1

### 공통 필드

```yaml
version: 1
id: search_api
type: http_replay

project:
  name: my-service
  root: /abs/project

run:
  repeats: 10
  warmup: 1
  timeout_seconds: 10

aggregate:
  strategy: median
  drop_highest: 1
  drop_lowest: 1
  noisy_threshold_cv: 0.25

baseline:
  select: latest_successful_same_scenario
```

`type` v1 지원 범위:

```text
http_replay       먼저 구현
pytest_profile    구현 완료
asgi_replay       FastAPI 전용 후속 구현
```

---

## http_replay Spec

외부 HTTP 서버 또는 ProfBoard가 관리하는 서버에 요청을 반복 실행한다.

```yaml
version: 1
id: search_api
type: http_replay

project:
  name: my-service
  root: /abs/project

setup:
  env:
    APP_ENV: test
    DATABASE_URL: sqlite:////tmp/profboard-test.db
  before_group:
    - .venv/bin/python scripts/reset_test_db.py
    - .venv/bin/python scripts/seed_test_data.py
  before_each: []

server:
  mode: managed
  command: .venv/bin/uvicorn app.main:app --port 8000
  cwd: /abs/project
  healthcheck:
    method: GET
    path: /health
  ready_timeout_seconds: 30

http:
  base_url: http://127.0.0.1:8000

run:
  repeats: 10
  warmup: 1
  timeout_seconds: 10

requests:
  - name: search basic
    method: GET
    path: /v1/search?q=test
    route: /v1/search
    headers: {}
  - name: create item
    method: POST
    path: /v1/items
    json:
      name: sample
      price: 10
```

`route`는 선택적 canonical route label이다. `path`와 별개로 저장되며, query string은 route key에서 제외한다.

`server.mode` 값:

```text
external   사용자가 이미 서버를 띄움
managed    ProfBoard가 command로 서버를 띄우고 종료
none       서버가 필요 없는 future mode
```

MVP는 `external`, `managed`를 지원한다.

---

## pytest_profile Spec

타깃 프로젝트의 pytest 실행 자체를 profiler로 분석한다.

```yaml
version: 1
id: pytest_core
type: pytest_profile

project:
  name: my-service
  root: /abs/project

command:
  run: .venv/bin/python -m pytest tests/core -q
  cwd: /abs/project

setup:
  env:
    APP_ENV: test
  before_group:
    - .venv/bin/python scripts/reset_test_db.py

profiler:
  name: py-spy
  output_format: speedscope

run:
  repeats: 10
  warmup: 1
  timeout_seconds: 300

aggregate:
  strategy: median

baseline:
  select: latest_successful_same_scenario
```

MVP에서는 `profiler.name: py-spy`가 기본이고, `profiler.name: memray`를 지정하면 scenario-group runner가 Memray capture/stats pipeline을 사용한다. `memray` 경로에서는 `output_format`이 무시된다.

---

## asgi_replay Spec

FastAPI 앱을 import하고 dependency override를 적용해 인프로세스 요청을 실행한다.

```yaml
version: 1
id: api_inprocess
type: asgi_replay

project:
  name: my-service
  root: /abs/project

app:
  import: app.main:app

dependency_overrides:
  app.dependencies.get_db: tests.fixtures.get_test_db
  app.dependencies.get_current_user: tests.fixtures.fake_user

setup:
  python:
    - tests.fixtures.seed_profboard_data

run:
  repeats: 10
  warmup: 1

requests:
  - name: search basic
    method: GET
    path: /v1/search?q=test
    route: /v1/search
```

이 mode는 DB mocking과 fake auth에 가장 편하지만 framework coupling이 크므로 Phase 3 이후로 둔다.

FastAPI 계열 앱은 ProfBoard의 route wrapper/helper를 재사용하면 `X-ProfBoard-Route` / `X-ProfBoard-Method` 헤더를 함께 노출할 수 있다.

---

## 실행 흐름

### POST `/scenario-specs/validate`

입력:

```json
{
  "scenario_path": "/abs/project/.profboard/scenarios/api_smoke.yml"
}
```

출력:

```json
{
  "valid": true,
  "scenario_id": "search_api",
  "scenario_type": "http_replay",
  "request_count": 2,
  "warnings": []
}
```

### POST `/scenario-groups/run`

입력:

```json
{
  "scenario_path": "/abs/project/.profboard/scenarios/api_smoke.yml",
  "base_run_id": null
}
```

실행 순서:

```text
1. scenario spec load/validate
2. group_id 생성
3. setup.before_group 실행
4. managed server가 있으면 start
5. healthcheck 대기
6. warmup 실행 후 결과는 group metadata에만 기록하거나 discard
7. repeats만큼 child run 생성
8. child run들을 aggregate
9. baseline 자동 선택
10. aggregate run의 baseline_of 설정
11. regression issue 및 compare summary 생성
12. server cleanup
```

출력:

```json
{
  "group_id": "search_api_20260419_120000",
  "scenario_id": "search_api",
  "scenario_type": "http_replay",
  "aggregate_run_id": "search_api_aggregate_20260419_120000",
  "child_run_count": 10,
  "representative_run_id": "search_api_20260419_120000_006",
  "outlier_run_ids": ["search_api_20260419_120000_004"],
  "baseline_run_id": "search_api_aggregate_20260418_100000",
  "stability": "stable",
  "regression_count": 1,
  "artifact_paths": [
    ".../runs/search_api_aggregate_20260419_120000/artifacts/scenario_group.json",
    ".../runs/search_api_aggregate_20260419_120000/artifacts/manifest.json"
  ]
}
```

### GET `/scenario-groups/{group_id}`

run group metadata를 반환한다.

### POST `/scenario-groups/{group_id}/aggregate`

이미 존재하는 child run들을 다시 집계한다. aggregate 알고리즘이 변경되었거나 outlier 정책을 바꾼 경우 사용한다.

---

## Aggregate Algorithm v1

### 입력

child run들의 다음 normalized files를 읽는다.

```text
normalized/summary.json
normalized/route_metrics.json
normalized/symbol_metrics.json
normalized/issues.json
normalized/profile_samples.json
```

### warmup 제거

`run.warmup` 횟수에 해당하는 앞쪽 run은 aggregate 계산에서 제외한다.

### 대표값

route metric은 `(method, route)`를 key로 묶는다.

각 metric은 다음 방식으로 집계한다.

```text
request_count   sum
sample_count    sum
error_count     sum
issue_count     sum
p50_ms          median
p95_ms          median
p99_ms          median
max_ms          max
wall_ms         median
cpu_pct         median
alloc_mb        median
hot_score       median
```

summary:

```text
p95_ms          route p95 median 중 max 또는 summarize_route_metrics 결과
total_issues    aggregate issues count
cpu_total_pct   child summary median
peak_alloc_mb   child summary median
```

### Outlier v1

전체 route p95 score를 child run별로 계산한다.

```text
score(run) = median(route.p95_ms for route in run)
```

`drop_highest`, `drop_lowest`가 있으면 먼저 제외한다. 이후 median absolute deviation 기반으로 명확한 outlier를 표시한다.

MVP에서는 outlier를 제거하되 삭제하지 않는다. `scenario_group.json`에 `outlier_run_ids`로 남긴다.

### Representative Run

aggregate vector와 child run vector 사이의 거리로 고른다.

```text
distance = sum(abs(child_route_p95 - aggregate_route_p95) for common routes)
```

가장 작은 child run을 `representative_run_id`로 둔다.

### Stability

route별 p95 coefficient of variation을 계산한다.

```text
cv = stdev(p95_ms) / mean(p95_ms)
```

하나라도 핵심 route의 cv가 `aggregate.noisy_threshold_cv`보다 크면 `stability=noisy`, 아니면 `stable`이다.

값:

```text
stable
noisy
insufficient_samples
failed
```

---

## Regression Rules v1

aggregate run끼리 비교한다.

### Route regression

기본 rule:

```text
target.p95_ms >= base.p95_ms * 1.20
and target.p95_ms - base.p95_ms >= 20
and target.request_count > 0
```

issue:

```json
{
  "issue_kind": "request_regression",
  "target_type": "route",
  "target_ref": "/v1/search",
  "score": 80.0,
  "severity": "high",
  "summary": "Route p95 increased from 100.0ms to 140.0ms",
  "evidence": {
    "base_p95_ms": 100.0,
    "target_p95_ms": 140.0,
    "delta_ms": 40.0,
    "delta_pct": 40.0,
    "stability": "stable"
  }
}
```

### Noisy comparison

`target.stability=noisy` 또는 `base.stability=noisy`이면:

- severity를 최대 `medium`으로 제한한다.
- evidence에 `comparison_confidence: "low"`를 포함한다.
- UI는 "needs rerun"을 표시한다.

---

## Auto Baseline Policy

입력에서 `base_run_id`가 있으면 항상 우선한다.

없으면 다음 순서로 선택한다.

```text
1. target aggregate meta.baseline_of
2. 같은 scenario_id, 같은 target, run_role=aggregate 중 가장 최근 successful older run
3. 같은 scenario_id, run_role=aggregate 중 가장 최근 older run
4. 기존 PROFBOARD_DEFAULT_BASELINE
5. 기존 latest older run
```

기존 `resolve_baseline_for_compare`는 유지하고, aggregate-aware 후보 정렬을 추가한다.

---

## Target Onboarding Skill

### 이름

```text
profboard-target-onboarding
```

### 목적

타깃 프로젝트에서 사용자가 다음 한 문장으로 시작할 수 있게 한다.

```text
이 프로젝트를 ProfBoard로 분석할 수 있게 설정해줘.
```

skill은 프로젝트를 탐색하고 `.profboard/` 파일을 생성한다.

```text
.profboard/
  project.yml
  scenarios/
    api_smoke.yml
    pytest_profile.yml
  README.md
```

### 탐색 순서

#### 1. 프로젝트 타입

확인 대상:

```text
pyproject.toml
requirements.txt
setup.cfg
setup.py
manage.py
package.json
docker-compose.yml
```

#### 2. Python/FastAPI route

확인 패턴:

```text
FastAPI()
APIRouter()
@app.get
@app.post
@router.get
@router.post
include_router
```

결과:

```text
route method/path 후보
app import 후보
uvicorn command 후보
healthcheck 후보
```

#### 3. 테스트 명령

확인 대상:

```text
pyproject.toml [tool.pytest.ini_options]
pytest.ini
tox.ini
Makefile
README.md
tests/
```

결과:

```text
.venv/bin/python -m pytest -q
python -m pytest -q
make test
```

#### 4. DB/setup 후보

확인 대상:

```text
.env.example
docker-compose.yml
alembic.ini
migrations/
scripts/*seed*
scripts/*reset*
tests/conftest.py
```

skill은 DB setup을 자동 확정하지 않는다. 후보를 README와 scenario TODO에 남긴다.

### 생성 파일: project.yml

```yaml
version: 1
name: my-service
root: /abs/project
framework:
  language: python
  web: fastapi
detected:
  app_import: app.main:app
  test_command: .venv/bin/python -m pytest -q
  routes:
    - method: GET
      path: /health
    - method: GET
      path: /v1/search
warnings:
  - Database setup was not confirmed. Review scenario setup.before_group.
```

### 생성 파일: api_smoke.yml

최소 동작 가능한 `external` mode로 생성한다. managed server command는 확신할 수 있을 때만 채운다.

```yaml
version: 1
id: api_smoke
type: http_replay

project:
  name: my-service
  root: /abs/project

server:
  mode: external

http:
  base_url: http://127.0.0.1:8000

run:
  repeats: 10
  warmup: 1
  timeout_seconds: 10

requests:
  - name: health
    method: GET
    path: /health

aggregate:
  strategy: median
  noisy_threshold_cv: 0.25

baseline:
  select: latest_successful_same_scenario
```

### 생성 파일: pytest_profile.yml

```yaml
version: 1
id: pytest_profile
type: pytest_profile

project:
  name: my-service
  root: /abs/project

command:
  run: .venv/bin/python -m pytest -q
  cwd: /abs/project

profiler:
  name: py-spy
  output_format: speedscope

run:
  repeats: 5
  warmup: 1
  timeout_seconds: 300

aggregate:
  strategy: median

baseline:
  select: latest_successful_same_scenario
```

---

## Backend Implementation Plan

### New modules

```text
backend/app/services/scenario_specs.py
backend/app/services/scenario_group_runner.py
backend/app/services/aggregate_runs.py
backend/app/routers/scenario_groups.py
```

### Modified modules

```text
backend/app/schemas.py
backend/app/main.py
backend/app/services/baselines.py
backend/app/services/scenario_runner.py
backend/app/storage/run_store.py
docs/02_api_spec.md
docs/04_normalized_schema.md
docs/05_roadmap.md
```

### New tests

```text
tests/test_scenario_specs.py
tests/test_scenario_group_runner.py
tests/test_aggregate_runs.py
tests/test_target_onboarding_contract.py
```

---

## UI Implementation Plan

Streamlit UI는 MVP에서 aggregate run을 일반 run처럼 보여도 된다. 이후 다음 표시를 추가한다.

```text
Scenario Groups
- group id
- scenario id
- aggregate run
- baseline run
- child run count
- representative run
- outliers
- stability
```

Overview에는 다음 chip을 추가한다.

```text
aggregate run
stable/noisy
10 runs, 1 warmup, 1 outlier
```

Compare는 aggregate run끼리 비교할 때 noisy warning을 표시한다.

---

## Skill Implementation Plan

### 위치

프로젝트 내부 skill로 먼저 둔다.

```text
skills/profboard-target-onboarding/SKILL.md
skills/profboard-target-onboarding/templates/project.yml
skills/profboard-target-onboarding/templates/api_smoke.yml
skills/profboard-target-onboarding/templates/pytest_profile.yml
```

### Skill output contract

skill은 다음 결과를 사용자에게 보고한다.

```text
Detected framework: FastAPI
Detected app import: app.main:app
Detected routes: 5
Generated:
- .profboard/project.yml
- .profboard/scenarios/api_smoke.yml
- .profboard/scenarios/pytest_profile.yml
Manual review needed:
- DB seed command not confirmed
- Auth header not configured
Next command:
curl -X POST http://127.0.0.1:8010/scenario-groups/run ...
```

---

## Security and Safety

- scenario path는 absolute path로 resolve하고 path traversal을 막는다.
- managed server process는 timeout과 cleanup을 보장한다.
- env 파일은 자동으로 읽더라도 secrets 값을 scenario 파일에 쓰지 않는다.
- setup command는 scenario 파일에 명시된 명령만 실행한다.
- skill은 DB reset/seed command를 임의 실행하지 않고 파일 생성 또는 사용자 확인 후 실행한다.
- response body 저장은 크기 제한을 둔다.

---

## MVP Scope

### 포함

```text
ScenarioSpec v1 parser/validator
http_replay scenario file 실행
external/managed server mode
repeat + warmup
run group metadata 저장
median aggregate run 생성
representative run 자동 선택
basic outlier 표시
latest aggregate baseline 자동 선택
target onboarding skill 초안
FastAPI route/test command 탐색
```

### 제외

```text
asgi_replay 실행
FastAPI dependency_overrides 자동 연결
Docker compose 자동 제어
복잡한 auth flow 자동 생성
분산 benchmark worker
```

---

## Acceptance Criteria

### Scenario file

- `.profboard/scenarios/api_smoke.yml`을 validate할 수 있다.
- invalid field, missing request, unsupported type은 명확한 error를 반환한다.

### Group run

- 하나의 scenario file로 child run 3개 이상을 생성할 수 있다.
- warmup run은 aggregate 계산에서 제외된다.
- aggregate run은 기존 `/runs/{run_id}` API에서 조회된다.
- aggregate run은 `normalized/route_metrics.json`과 `normalized/issues.json`를 가진다.
- `pytest_profile` scenario file도 child run과 aggregate run을 생성할 수 있다.
- `pytest_profile` aggregate run은 `normalized/symbol_metrics.json`을 가진다.

### Aggregate

- median p95를 계산한다.
- representative run을 자동 선택한다.
- outlier run을 metadata에 기록한다.
- noisy/stable을 구분한다.

### Baseline

- 같은 scenario id의 이전 aggregate run을 자동 baseline으로 선택한다.
- 명시적 `base_run_id`는 자동 선택보다 우선한다.
- baseline이 없으면 compare는 기존처럼 unresolved를 반환한다.

### Target onboarding skill

- FastAPI 예제 프로젝트에서 route 후보를 찾는다.
- pytest 명령 후보를 찾는다.
- `.profboard/project.yml`과 최소 `api_smoke.yml`을 생성한다.
- DB/auth/setup이 불확실하면 자동 확정하지 않고 TODO를 남긴다.

---

## Implementation Phases

### Phase A. Contract and Validation

```text
1. ScenarioSpec models 추가
2. YAML/JSON loader 추가
3. /scenario-specs/validate route 추가
4. docs/02_api_spec.md와 tests/test_scenario_specs.py 추가
```

### Phase B. HTTP Scenario Group Runner

```text
1. scenario_group_runner service 추가
2. external/managed server mode 구현
3. existing run_scenario 재사용 또는 request executor 분리
4. child run 생성 규칙 추가
5. /scenario-groups/run route 추가
```

### Phase C. Aggregate Run

```text
1. aggregate_runs service 추가
2. route metric median aggregation 구현
3. representative/outlier/stability 계산
4. aggregate run write 구현
5. artifact manifest 업데이트
```

### Phase D. Auto Baseline

```text
1. RunMeta optional aggregate fields 추가
2. baselines resolver aggregate-aware selection 추가
3. compare/export regression behavior 검증
```

### Phase E. Target Onboarding Skill

```text
1. skill instruction 작성
2. FastAPI route discovery 절차 작성
3. pytest command discovery 절차 작성
4. .profboard templates 추가
5. example target project로 수동 검증
```

### Phase F. UI polish

```text
1. aggregate badge 표시
2. scenario group summary 표시
3. stability/noisy warning 표시
4. child runs expander 추가
```

---

## Open Decisions

1. YAML parser dependency
   - resolved: `PyYAML`을 dependency에 추가해 YAML/JSON scenario file 둘 다 지원한다.

2. setup command 실행 권한
   - API 호출만으로 arbitrary command를 실행할 수 있으므로 local-only guard 또는 explicit allow flag가 필요하다.

3. response body 저장 제한
   - 기본 최대 bytes를 정해야 한다. 제안값: 64KB.

4. managed server port collision
   - spec에 고정 port를 둘지, ProfBoard가 free port를 주입할지 결정해야 한다.

5. child run 노출
   - UI 기본 목록에서 child run을 숨길지, aggregate 우선 정렬만 할지 결정해야 한다.
