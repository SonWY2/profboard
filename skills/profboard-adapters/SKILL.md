---
name: profboard-adapters
description: "ProfBoard MVP의 profiler adapter와 ingest 계획을 담당하는 스킬. backend/app/adapters/*.py, docs/06_integration_plan.md, py-spy, pyinstrument, VizTracer, Scalene, Memray, Pyroscope command and normalization work에 반드시 사용."
---

# ProfBoard Adapters Skill

프로파일러별 입력을 공통 스키마로 바꾸는 스킬이다. 원본 artifact를 보존하고, 정규화는 그 위에 얹는다.

## 사용할 때
- 새 profiler adapter를 추가할 때
- command template이나 output path를 바꿀 때
- raw artifact와 normalized output의 연결을 정리할 때
- integration plan을 코드로 옮길 때

## 작업 순서
1. 통합 계획과 adapter base를 읽는다.
2. profiler별 원본 형식과 필요한 정규화 필드를 분리한다.
3. raw artifact를 먼저 보존하는 경로를 정한다.
4. parser를 얇게 유지하고, 불확실한 값은 숨기지 않는다.
5. 명령어와 출력 파일명을 명시한다.

## 확인할 것
- 각 profiler의 command가 재현 가능한가
- raw artifact가 삭제되지 않는가
- normalized output이 UI와 backend가 기대하는 shape인가
- profiler별 차이를 공통 인터페이스가 감추고 있는가

## 출력 형태
- adapter 코드
- command template
- ingest/normalization 메모

## 피해야 할 것
- profiler별 형식을 UI에 새게 하는 것
- raw payload 없이 추정치만 저장하는 것
- 하나의 parser로 모든 profiler를 억지로 덮는 것

