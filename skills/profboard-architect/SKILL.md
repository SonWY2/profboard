---
name: profboard-architect
description: "ProfBoard MVP의 아키텍처, 정규화 스키마, compare 규칙, 로드맵을 정리하는 스킬. docs/01_architecture.md, docs/04_normalized_schema.md, docs/05_roadmap.md, 계약 변경, issue taxonomy, run layout, schema drift 작업에 반드시 사용."
---

# ProfBoard Architect Skill

아키텍처와 공통 계약을 정리하는 스킬이다. 구현보다 먼저 읽고, 구현을 바꿀 때는 계약이 어디에 퍼지는지 먼저 적는다.

## 사용할 때
- 새 run 필드나 issue type이 필요할 때
- API와 UI가 같은 shape을 읽는지 점검할 때
- compare 규칙이나 run store layout을 바꿀 때
- 문서와 코드가 어긋났을 때

## 작업 순서
1. 관련 문서와 코드 파일을 같이 읽는다.
2. 현재 계약을 한 문단으로 요약한다.
3. 바뀌는 필드와 영향받는 파일을 나눈다.
4. 호환 경로가 있으면 우선 그걸 쓴다.
5. 필요하면 문서와 코드 패치를 함께 낸다.

## 확인할 것
- `RunMeta`, `Symbol`, `Issue`, `CompareResponse`의 필드가 안정적인가
- `runs/<run_id>/normalized/*` 구조가 유지되는가
- UI가 profiler별 포맷을 직접 보지 않는가
- raw artifact를 버리지 않는가

## 출력 형태
- 짧은 설계 메모
- 문서 수정안
- 계약 변경의 파급 범위

## 피해야 할 것
- 구현 세부를 길게 늘어놓는 것
- 계약 변경을 한 번에 여러 축으로 섞는 것
- UI가 직접 backend 내부 구조를 알아야 하는 형태

