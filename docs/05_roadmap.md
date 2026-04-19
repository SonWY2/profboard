# 05. 로드맵

## Phase 1. MVP
- file-based run store
- static analyzer
- overview/code map/flame/compare UI
- demo run generator

## Phase 2. CPU ingest
- py-spy speedscope parser
- Austin live session metadata ingest (implemented)
- symbol metric aggregation

## Phase 3. request / async
- pyinstrument JSON ingest
- VizTracer ingest
- route-level p50/p95 계산

## Phase 4. memory
- Scalene JSON ingest
- Memray summary parser
- leak heuristic 보강

## Phase 5. automation
- file watch (scan/poll MVP, implemented)
- baseline auto select (implemented)
- git diff 연동 (implemented)
- CI artifact import MVP: `directory`, `zip`, `tar`/`tar.gz` run tree import via `/ci/import` (implemented)

## Phase 6. collaboration
- PR comment summary (implemented)
- markdown export (implemented)
- issue pinning / annotation (implemented)

## Phase 7. scenario automation
- ScenarioSpec v1 parser/validator
- scenario group runner for repeated `http_replay` and `pytest_profile`
- aggregate run generation with representative/outlier/stability metadata
- aggregate-aware baseline auto select
- target onboarding skill for generating `.profboard/` scenario files

Design reference: `docs/07_scenario_groups_and_target_onboarding.md`

## Phase 8. full implementation
- adapter registry for profiler and scenario execution
- `asgi_replay` first-class support
- worker / sandbox-backed execution
- evidence-rich target onboarding bundle
- stability policy and aggregate-first UX hardening

Design reference: `docs/08_full_implementation_design.md`
