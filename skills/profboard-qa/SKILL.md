---
name: profboard-qa
description: "ProfBoard MVP의 테스트, 회귀 검증, demo run assertion, API/UI/adapter 계약 교차 검증을 담당하는 스킬. tests/, scripts/generate_demo_run.py, visible behavior checks, regression work에 반드시 사용."
---

# ProfBoard QA Skill

변경이 진짜로 맞는지 확인하는 스킬이다. 숫자보다 계약과 재현성을 먼저 본다.

## 사용할 때
- 새 테스트를 추가할 때
- backend, dashboard, adapter가 같이 바뀌었을 때
- demo run이나 fixture를 점검할 때
- 회귀를 재현하고 줄여야 할 때

## 작업 순서
1. 변경된 파일과 관련 테스트를 먼저 읽는다.
2. 기대 shape와 실제 shape를 비교한다.
3. 최소 fixture로 재현 가능한 테스트를 만든다.
4. API, 로컬, UI의 경계를 나눠서 확인한다.
5. 실패 시 원인과 증상을 분리해서 적는다.

## 확인할 것
- `test_static_analyzer`와 `test_compare` 같은 작은 불변식이 유지되는가
- demo run이 UI와 API를 동시에 지지하는가
- 빈 데이터와 예외 경로가 깨지지 않는가
- 계약 변경이 테스트에 반영되는가

## 출력 형태
- pytest 가능한 테스트
- 재현 절차
- 검증 결과 요약

## 피해야 할 것
- flaky한 테스트를 그대로 두는 것
- 숫자만 맞고 shape이 틀린 상태를 통과시키는 것
- 실패 원인을 한 문장에 뭉개는 것
