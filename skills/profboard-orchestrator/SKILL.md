---
name: profboard-orchestrator
description: "ProfBoard MVP의 하네스를 조율하는 오케스트레이터. 하네스 생성, backend/app, frontend/streamlit_app.py, docs, adapters, tests가 함께 얽힌 작업, 계약 변경, 회귀 수정, 다시 실행, 부분 수정, 이전 결과 개선 요청 시 반드시 사용."
---

# ProfBoard Orchestrator

ProfBoard MVP의 분석/백엔드/대시보드/프로파일러 통합 작업을 조율하는 상위 스킬이다.

## 실행 모드: 에이전트 팀

이 프로젝트는 모듈 경계가 분명하다. 2개 이상의 영역이 함께 움직이면 팀으로 분리하고, 각 팀원이 자기 파일과 계약을 책임지게 한다.

## 권장 팀 구성

| 팀원 | 역할 | 주 담당 파일 |
|------|------|--------------|
| profboard-architect | 아키텍처/스키마/로드맵 | `docs/01_architecture.md`, `docs/04_normalized_schema.md`, `docs/05_roadmap.md` |
| profboard-backend | API/저장소/비교/정적 분석 | `backend/app/*.py`, `scripts/generate_demo_run.py` |
| profboard-dashboard | Streamlit UI | `frontend/streamlit_app.py`, `docs/03_ui_spec.md` |
| profboard-adapters | profiler ingest/adapter | `backend/app/adapters/*.py`, `docs/06_integration_plan.md` |
| profboard-qa | 테스트/검증 | `tests/`, demo fixtures |

## 워크플로우

### Phase 0: 컨텍스트 확인
1. 기존 변경이나 중간 산출물이 있으면 먼저 읽는다.
2. 사용자가 부분 수정인지, 새 작업인지, 재실행인지 구분한다.
3. 계약 변경인지, 구현 변경인지, 검증인지 분리한다.

### Phase 1: 문제 분해
1. 입력에서 영향받는 모듈을 고른다.
2. 스키마와 UI, backend와 adapter 같은 연결부를 먼저 적는다.
3. 필요한 경우 `_workspace/`에 중간 메모를 둔다.

### Phase 2: 팀 배치
1. 한 영역만 건드리면 해당 specialist만 쓴다.
2. 계약이 바뀌면 architect + backend + qa를 묶는다.
3. UI 변화가 있으면 dashboard를 항상 포함한다.
4. ingest 변화가 있으면 adapters를 포함한다.

### Phase 3: 병렬 작업
1. 각 에이전트는 자기 파일을 읽고 수정한다.
2. 애매한 계약은 architect에게 먼저 정리시킨다.
3. backend와 dashboard의 shape이 엇갈리면 backend 응답을 우선 정리한다.

### Phase 4: 통합
1. 백엔드 응답, UI 로딩, adapter output, 테스트를 같은 계약으로 맞춘다.
2. raw artifact 보존과 normalized output을 동시에 확인한다.
3. 충돌이 있으면 삭제보다 호환 경로를 우선한다.

### Phase 5: 검증
1. 관련 테스트를 실행한다.
2. demo run과 API/local 모드를 같이 본다.
3. 결과를 간단하게 요약하고, 남은 리스크를 적는다.

## 데이터 흐름

```text
문제 입력
  ↓
architect → backend / dashboard / adapters / qa
  ↓
정규화된 run 데이터 + UI + 테스트
  ↓
최종 요약
```

## 에러 핸들링

- 1개 영역 실패: 1회 재시도 후, 그래도 실패하면 누락을 명시하고 진행한다.
- 계약 충돌: 출처를 지우지 말고 양쪽을 함께 적는다.
- 테스트 실패: 원인과 현상을 분리하고, fixture가 부족하면 작은 fixture로 다시 검증한다.

## 테스트 시나리오

### 정상 흐름
1. 사용자가 “새 profiler ingest를 추가해줘”라고 요청한다.
2. architect가 스키마 영향을 정리한다.
3. backend가 API와 저장소를 맞춘다.
4. adapters가 raw artifact 경로와 parser를 정의한다.
5. qa가 demo run과 테스트를 확인한다.
6. 최종 요약에 변경 파일과 검증 결과를 적는다.

### 에러 흐름
1. dashboard가 backend 응답 shape과 다르게 코드를 바꾼다.
2. qa가 깨진 화면/테스트를 발견한다.
3. orchestrator가 backend와 dashboard를 다시 묶어 계약을 맞춘다.
4. 수정 후 같은 테스트를 다시 실행한다.
5. 결과에 “응답 shape 변경으로 인한 회귀”를 명시한다.

## 후속 작업 키워드

`다시 실행`, `재실행`, `업데이트`, `수정`, `보완`, `부분만 다시`, `이전 결과 기반으로`, `결과 개선`

