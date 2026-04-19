---
name: profboard-backend
description: "ProfBoard MVP의 FastAPI 백엔드, run store, compare, static analyzer, demo run 생성을 수행하는 스킬. backend/app/*.py, scripts/generate_demo_run.py, docs/02_api_spec.md, storage and API contract work에 반드시 사용."
---

# ProfBoard Backend Skill

백엔드 계약을 직접 바꾸는 스킬이다. API, 저장소, 비교 로직, 정적 분석은 서로 맞물리므로 분리해서 보되, 응답 shape는 한 번에 맞춘다.

## 사용할 때
- FastAPI route를 추가/수정할 때
- run store 저장 구조를 바꿀 때
- compare 수치나 summary를 바꿀 때
- static analyzer나 demo run을 손볼 때

## 작업 순서
1. `docs/02_api_spec.md`와 관련 코드부터 읽는다.
2. 읽기 경로와 쓰기 경로를 함께 찾는다.
3. 필요한 필드만 추가하고 기존 shape는 최대한 유지한다.
4. 관련 테스트를 같이 고친다.
5. demo run으로 흐름을 한번 확인한다.

## 확인할 것
- route 응답이 문서와 맞는가
- `runs/<run_id>/normalized/*`가 일관되게 쓰이는가
- `list_runs`, `get_run`, `compare`, `analyze/static`가 서로 같은 계약을 보는가
- 테스트가 숫자뿐 아니라 shape도 확인하는가

## 출력 형태
- 코드 패치
- 테스트 추가/수정
- 저장 구조 변경 메모

## 피해야 할 것
- UI를 위한 임시 필드를 backend에 묻히는 것
- 읽기만 바꾸고 쓰기를 남겨두는 것
- demo와 실제 run 계약을 다르게 만드는 것

