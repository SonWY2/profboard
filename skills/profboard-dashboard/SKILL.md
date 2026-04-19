---
name: profboard-dashboard
description: "ProfBoard MVP의 Streamlit 대시보드와 시각화를 다루는 스킬. frontend/streamlit_app.py, docs/03_ui_spec.md, API/local data loading, overview/code map/flame/compare 화면 수정에 반드시 사용."
---

# ProfBoard Dashboard Skill

사용자가 바로 보는 화면을 다루는 스킬이다. 설명보다 탐색과 비교가 먼저 보이게 만들고, 데이터가 비어도 화면은 유지한다.

## 사용할 때
- Streamlit 레이아웃이나 차트를 바꿀 때
- API 모드와 로컬 모드를 동시에 맞춰야 할 때
- overview, code map, flame, compare 화면을 수정할 때
- 화면이 backend 응답 shape에 맞는지 점검할 때

## 작업 순서
1. UI 명세와 현재 데이터를 같이 읽는다.
2. 로컬 모드와 API 모드의 로딩 경로를 같이 본다.
3. 차트보다 표와 상태부터 맞춘다.
4. 레이아웃이 흔들리지 않게 고정한다.
5. 빈 데이터와 실패 경로를 같이 확인한다.

## 확인할 것
- `frontend/streamlit_app.py`의 화면별 책임이 유지되는가
- `summary`, `issues`, `code_map`, `flame`, `line_metrics`가 같은 계약을 보는가
- 빈 run이나 빈 차트에서 화면이 깨지지 않는가
- 표와 차트가 같은 숫자를 보여주는가

## 출력 형태
- Streamlit 패치
- 시각화 조정
- UI 검증 메모

## 피해야 할 것
- 화면마다 다른 데이터 규칙을 만드는 것
- 차트만 고치고 로딩/빈 상태를 방치하는 것
- backend 계약과 무관하게 UI만 임의로 바꾸는 것

