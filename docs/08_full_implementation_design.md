# 08. Full Implementation Design

## 0. 문서 위치

이 문서는 ProfBoard의 전체 구현 설계서다. 현재 구현된 scenario automation MVP를 출발점으로 두고, 아래 문서들과 함께 읽는다.

- `docs/01_architecture.md`: 상위 분석 아키텍처
- `docs/02_api_spec.md`: 현재 API 계약
- `docs/04_normalized_schema.md`: normalized run schema
- `docs/07_scenario_groups_and_target_onboarding.md`: scenario group / onboarding 상세 설계

이 문서는 위 문서들을 하나의 실행 가능한 시스템으로 묶는 역할을 한다.

---

## 1. 목표

ProfBoard의 최종 목표는 다음 흐름을 하나의 제품으로 제공하는 것이다.

```text
타깃 프로젝트를 처음 접한다
→ 프로젝트 구조와 실행 진입점을 발견한다
→ scenario bundle을 생성한다
→ scenario를 반복 실행한다
→ child run을 aggregate run으로 요약한다
→ stable baseline을 자동 선택한다
→ regression을 비교/요약한다
→ UI, markdown, PR comment로 전달한다
```

핵심은 profiler를 새로 만드는 것이 아니라, **타깃 프로젝트의 실행 환경을 발견하고, 그 실행 결과를 동일한 계약으로 정규화한 뒤, 반복 가능한 분석 워크플로우로 만드는 것**이다.

---

## 2. 현재 상태와 한계

### 구현된 것

- `ScenarioSpec v1` validate
- `http_replay` / `pytest_profile` scenario group 실행
- aggregate run 생성
- representative / outlier / stability 메타 기록
- aggregate-aware baseline auto select
- target onboarding skill 초안
- `py-spy`, `pyinstrument`, `viztracer`, `scalene` 중심의 `pytest_profile` MVP

### 남은 한계

- 실행 경로가 scenario type별 분기 코드에 묶여 있다.
- profiler 실행이 adapter 계약이 아니라 runner 내부 구현에 가깝다.
- `asgi_replay`가 없다.
- local synchronous 실행만 가정한다.
- discovery skill이 템플릿을 만들 수는 있지만, 실행 가능한 bundle 전체를 만들기에는 정보가 부족하다.
- noisy 결과를 정책적으로 다루는 레이어가 아직 얇다.

이 문서의 목적은 위 한계를 제거하는 전체 설계를 정의하는 것이다.

---

## 3. 제품 경계

### ProfBoard가 하는 일

- target project의 API, test, server entrypoint를 발견한다.
- scenario bundle을 생성한다.
- scenario를 repeat / warmup 규칙에 따라 실행한다.
- raw artifact를 보존한다.
- normalized schema로 정규화한다.
- run group과 aggregate run을 만든다.
- baseline과 compare한다.
- UI, export, PR summary로 전달한다.

### ProfBoard가 하지 않는 일

- profiler 자체를 새로 구현하지 않는다.
- target project의 비밀값을 자동으로 복제하지 않는다.
- 사용자가 가진 전체 테스트 전략을 대체하지 않는다.
- 프로젝트별 운영 정책을 추측해서 강제로 고정하지 않는다.

---

## 4. Target Architecture

```mermaid
flowchart LR
  A["Target project"] --> B["Discovery skill"]
  B --> C["Scenario bundle (.profboard/)"]
  C --> D["Scenario compiler"]
  D --> E["Execution coordinator"]
  E --> F["Worker / sandbox / managed server"]
  F --> G["Raw artifacts"]
  G --> H["Normalizer / adapter registry"]
  H --> I["Normalized run store"]
  I --> J["Aggregate / baseline / compare"]
  J --> K["UI / markdown / PR comment / export"]
```

### 레이어 설명

#### 4.1 Discovery layer

타깃 프로젝트를 읽고 무엇을 실행할 수 있는지 찾는다.

- route candidate
- pytest command
- server command
- healthcheck
- DB reset / seed command
- env file / env var hints
- dependency override candidate

#### 4.2 Scenario bundle layer

Discovery 결과를 `.profboard/` 아래에 남긴다. 이 bundle은 사람이 읽을 수 있어야 하고, ProfBoard가 다시 실행할 수 있어야 한다.

#### 4.3 Execution layer

scenario bundle을 실제 run으로 바꾸는 레이어다.

- `http_replay`
- `pytest_profile`
- `asgi_replay`

#### 4.4 Normalization layer

profiler / replay output을 common schema로 바꾼다.

- `summary.json`
- `symbols.json`
- `edges.json`
- `symbol_metrics.json`
- `line_metrics.json`
- `route_metrics.json`
- `profile_samples.json`
- `issues.json`

#### 4.5 Analysis layer

aggregate, stability, baseline, compare, regression issue creation을 담당한다.

#### 4.6 Presentation layer

UI, markdown export, PR comment export, future automation hooks를 담당한다.

---

## 5. 도메인 모델

### 5.1 Project Bundle

target project에 대한 실행 가능 bundle이다.

예시 파일:

- `.profboard/project.yml`
- `.profboard/scenarios/api_smoke.yml`
- `.profboard/scenarios/pytest_profile.yml`
- `.profboard/scenarios/asgi_replay.yml` optional
- `.profboard/evidence/*.json`

Bundle은 단순 설정 파일 묶음이 아니라, **프로젝트 실행에 대한 machine-readable contract**다.

### 5.2 Scenario Spec

scenario는 repeat 가능한 분석 작업 단위다. 상세 schema는 `docs/07_scenario_groups_and_target_onboarding.md`의 `ScenarioSpec v1`을 따른다.

핵심 필드:

- `id`
- `type`
- `project.root`
- `run.repeats`
- `run.warmup`
- `setup`
- `baseline`
- type-specific fields

### 5.3 Scenario Group

같은 scenario를 여러 번 실행한 묶음이다.

핵심 값:

- `group_id`
- `scenario_id`
- `scenario_type`
- `child_run_ids`
- `representative_run_id`
- `outlier_run_ids`
- `stability`
- `baseline_run_id`
- `aggregate_run_id`

### 5.4 Run Meta

기존 run 메타에 아래 필드를 확장한다.

- `scenario_id`
- `scenario_type`
- `group_id`
- `run_role` = `single | child | aggregate`
- `aggregate_of`
- `representative_run_id`
- `stability`

### 5.5 Baseline Selection

baseline은 explicit 또는 auto policy로 선택된다.

선택 우선순위:

1. `base_run_id`
2. 같은 `scenario_id`의 이전 aggregate
3. 같은 `scenario_id` + compatible `target`
4. repo / project default baseline
5. unresolved

### 5.6 Stability

stability는 단일 숫자가 아니라 정책이다.

- `stable`
- `noisy`
- `insufficient_samples`

repeat 결과가 흔들리면 regression을 강하게 단정하지 않는다.

---

## 6. Scenario 실행 모델

### 6.1 공통 lifecycle

```text
validate
→ prepare
→ setup.before_group
→ warmup
→ child run 반복
→ aggregate
→ baseline select
→ compare / issue 생성
→ cleanup
```

### 6.2 http_replay

외부 HTTP 서버 또는 ProfBoard가 관리하는 서버에 요청을 반복 실행한다.

필요 기능:

- server command
- healthcheck
- request replay
- DB seed/reset
- auth / headers / json payload

### 6.3 pytest_profile

테스트 실행 자체를 profiler로 감싼다.

필요 기능:

- test command
- profiler wrapper / attach / postprocess
- working directory
- env setup
- repeat / warmup

### 6.4 asgi_replay

Python 앱을 import해서 인프로세스로 replay 한다.

필요 기능:

- app import
- dependency overrides
- fake auth / fake db
- test client or in-process request driver

`asgi_replay`는 FastAPI 계열에서 가치가 높지만 framework coupling이 있으므로, adapter layer가 충분히 성숙할 때 본격 확장한다.
FastAPI target은 route wrapper/helper를 재사용해 `X-ProfBoard-Route` / `X-ProfBoard-Method`를 노출할 수 있다.

---

## 7. Profiler Adapter Architecture

현재는 `pytest_profile_runner.py` 안에 profiler별 분기가 남아 있다. 최종 구조는 adapter registry 기반이어야 한다.

### 7.1 Adapter interface

각 profiler adapter는 아래를 제공한다.

- `name`
- `can_wrap_command`
- `can_attach`
- `supported_output_formats`
- `prepare_command`
- `collect_artifacts`
- `normalize`
- `postprocess`

### 7.2 Capability matrix

| Profiler | MVP status | Mode | Notes |
|---|---|---|---|
| `py-spy` | supported | wrapper | `speedscope` 중심 |
| `pyinstrument` | supported | wrapper / ingest | request-focused |
| `viztracer` | supported | wrapper | timeline-friendly |
| `scalene` | supported | wrapper / ingest | line + memory |
| `memray` | supported | wrapper / ingest / postprocess | allocation / leak; pytest_profile uses Memray runner and stats JSON normalization |
| `austin` | planned | live attach | CPU sampling |
| `pyroscope` | planned | remote / stream | service integration |

### 7.3 Adapter responsibility

runner는 profiler 세부를 직접 알지 않아야 한다.

좋은 구조:

```text
Scenario executor -> profiler adapter -> raw artifact -> normalizer
```

나쁜 구조:

```text
Scenario executor -> if profiler == X -> special case
```

### 7.4 Output normalization

adapter는 profiler 원본을 그대로 보존하고, normalized schema 생성은 별도 step으로 남긴다.

이 방식은 parser가 바뀌어도 raw artifact 재처리 가능성을 유지한다.

---

## 8. Worker / Sandbox Execution

### 8.1 왜 필요한가

local synchronous 실행만으로는 다음이 어렵다.

- long-running test suite
- managed server lifecycle
- isolated temp workspace
- flaky cleanup
- parallel scenario execution
- retry / cancel / timeout

### 8.2 Worker model

execution coordinator는 job을 만든다.

job 상태:

- `queued`
- `running`
- `succeeded`
- `failed`
- `canceled`

job payload:

- scenario spec
- resolved commands
- env snapshot
- project root
- expected outputs
- timeout / retry policy

### 8.3 Sandbox rules

- temp workspace를 사용한다.
- secrets는 복제하지 않는다.
- stdout / stderr / exit code를 보존한다.
- artifact path를 명시적으로 반환한다.
- cleanup은 실패해도 최종적으로 수행한다.

### 8.4 Execution modes

1. `local`
   - 개발 편의용
   - 현재 MVP와 가장 가깝다

2. `managed`
   - ProfBoard가 server command를 시작하고 종료한다
   - api replay에 적합하다

3. `in_process`
   - ASGI / FastAPI 계열에 적합하다
   - dependency override가 가능할 때 유리하다

4. `worker_backed`
   - full implementation 목표
   - job queue / isolation / retry 지원

---

## 9. Discovery and Target Onboarding Skill

### 9.1 역할

`profboard-target-onboarding` skill은 처음 보는 프로젝트에서 ProfBoard가 실행 가능한 입력을 만들도록 돕는다.

### 9.2 탐색 순서

1. 프로젝트 타입 식별
2. route / handler discovery
3. test command discovery
4. server command discovery
5. healthcheck candidate discovery
6. DB reset / seed command discovery
7. env / compose / fixture discovery
8. evidence 저장
9. scenario bundle 생성

### 9.3 Evidence model

자동 생성된 bundle에는 반드시 근거가 남아야 한다.

예:

- 발견한 파일 경로
- 참조한 라인 / 심볼
- 사용한 커맨드
- 신뢰도 점수
- 왜 이 후보를 선택했는지

### 9.4 생성물

최소 생성 파일:

- `.profboard/project.yml`
- `.profboard/scenarios/api_smoke.yml`
- `.profboard/scenarios/pytest_profile.yml`

선택 생성 파일:

- `.profboard/scenarios/asgi_replay.yml`
- `.profboard/evidence/*.json`
- `.profboard/README.md`

### 9.5 신뢰도 규칙

skill은 발견 결과를 확신 수준과 함께 기록한다.

- `high`: 명시적 command / route / app import
- `medium`: 관례 기반 추론
- `low`: fallback candidate

낮은 신뢰도 결과는 자동 실행 대상이 아니라 사용자 검토 대상이 된다.

---

## 10. Storage and Artifact Model

### 10.1 Run storage

기존 run store는 유지한다.

```text
runs/<run_id>/
  meta.json
  normalized/
  artifacts/
```

### 10.2 Aggregate run storage

aggregate run도 일반 run처럼 저장한다.

```text
runs/<aggregate_run_id>/
  meta.json
  normalized/
  artifacts/
    scenario_group.json
    manifest.json
```

### 10.3 Scenario group artifact

scenario group artifact에는 child run list, representative, outlier, baseline, stability가 포함된다.

### 10.4 Bundle storage

target project 내부 `.profboard/`는 프로젝트의 실행 계획을 담고,
ProfBoard run store는 실제 실행 결과를 담는다.

이 둘을 분리해야 discovery와 execution이 섞이지 않는다.

---

## 11. API and UI Contract

### 11.1 Core API

- `POST /scenario-specs/validate`
- `POST /scenario-groups/run`
- `GET /scenario-groups/{group_id}`
- `POST /scenario-groups/{group_id}/aggregate`
- `GET /runs/{run_id}`
- `GET /compare`
- `GET /baselines/select`
- `POST /runs/{run_id}/exports/markdown`
- `POST /runs/{run_id}/exports/pr-comment`

### 11.2 UI surfaces

- Overview
- Scenario Groups
- Run detail
- Compare
- Onboarding assistant output
- Baseline selection explanation

### 11.3 UX rule

UI는 child run을 1차 주인공으로 보여주지 않는다. 기본 뷰는 aggregate run이다.

---

## 12. Implementation Phases

### Phase A. Contract unification

목표:

- scenario executor와 profiler adapter 계약 정의
- `http_replay` / `pytest_profile` branching 축소
- normalized schema와 storage contract 고정

### Phase B. asgi_replay

목표:

- dependency override 기반 in-process replay
- FastAPI 우선 지원
- DB / auth fake injection

### Phase C. Worker-backed execution

목표:

- job queue
- sandbox workspace
- managed server lifecycle
- retry / cancel / timeout

### Phase D. Discovery skill v2

목표:

- evidence-rich onboarding bundle
- confidence score
- more project types

### Phase E. Profiler adapter expansion

목표:

- `memray`
- `austin`
- `pyroscope`
- postprocess / conversion pipeline

### Phase F. Reliability policy

목표:

- median / trimmed aggregate
- stability classification
- noisy warning and compare gating

### Phase G. UI / export hardening

목표:

- aggregate-first UI
- compare summary
- PR comment / markdown export refinement

---

## 13. Definition of Done

다음이 가능하면 full implementation으로 본다.

1. 처음 보는 FastAPI 프로젝트에서 skill이 실행 가능 bundle을 만든다.
2. bundle만으로 `http_replay` 또는 `pytest_profile` scenario를 반복 실행한다.
3. child run이 자동으로 aggregate run으로 요약된다.
4. 같은 scenario의 이전 aggregate가 baseline으로 선택된다.
5. unstable 결과는 noisy로 표시된다.
6. compare 결과가 UI, markdown, PR comment에서 일관된다.
7. raw artifact와 normalized result가 함께 보존된다.
8. execution을 profiler type별 branch가 아니라 adapter registry로 확장할 수 있다.

---

## 14. Open Decisions

### 14.1 Scenario compiler 위치

scenario bundle을 읽는 compiler를 backend service로 둘지, 별도 CLI로 둘지 결정이 필요하다.

### 14.2 Worker substrate

job queue를 내부 queue로 시작할지, 외부 worker system으로 시작할지 결정이 필요하다.

### 14.3 Dependency overrides

ASGI replay에서 framework-specific override 방식을 어디까지 일반화할지 결정이 필요하다.

### 14.4 Stability threshold

CV, IQR, trimmed mean, median-of-means 중 어떤 정책을 v1 default로 둘지 결정이 필요하다.

### 14.5 Multi-service support

단일 서비스 프로젝트를 우선할지, multi-service bundle을 처음부터 넣을지 결정이 필요하다.

---

## 15. 권장 구현 순서

1. profiler adapter contract를 먼저 분리한다.
2. `pytest_profile`를 adapter-driven runner로 바꾼다.
3. `asgi_replay`를 추가한다.
4. worker-backed execution을 붙인다.
5. skill이 evidence-rich bundle을 생성하게 만든다.
6. stability와 baseline policy를 강화한다.
7. UI와 export를 aggregate-first로 정리한다.

이 순서가 현재 MVP를 가장 적은 파괴로 full implementation으로 옮기는 경로다.
