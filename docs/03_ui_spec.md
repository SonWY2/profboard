# 03. UI 명세

## 전체 네비게이션

```text
Sidebar
├─ data source mode (API / Local)
├─ backend url
├─ run 선택
├─ base run 선택(compare)
└─ refresh
```

상단 구조:

```text
Hero card
├─ 대시보드 목적
├─ 핵심 해석 chip: 높은 점수 = 먼저 확인 / API flow graph / live test / baseline compare
└─ 접힌 화면 지도
   ├─ 급한 문제     → Overview      → 결론
   ├─ 의심 코드     → Code Map      → 구조
   ├─ 느린 호출     → Flame         → 흐름
   ├─ 라인/메모리   → Line & Memory → 파일
   ├─ 나빠졌나      → Compare       → 비교
   └─ 직접 돌리기   → Live Test     → 새 run
```

---

## 화면 1. Overview

목적:
- 지금 가장 중요한 문제를 빠르게 식별
- 초보자도 표의 전문용어를 바로 해석할 수 있게 한다

구성:
```text
+------------------------------------------------------+
| Current run: demo_target                             |
| 점수는 좋은 점수가 아닙니다                          |
| 용어 빠른 설명(접힘)                                 |
+------------------------------------------------------+
| 오늘 볼 결론                                         |
| 가장 먼저 확인 issue | 코드 후보 | 요청 경로 후보     |
+------------------------------------------------------+
| CPU total | P95 | Peak alloc | Issues                |
+------------------------------------------------------+
| 문제 후보: 높을수록 먼저 확인                         |
| 1. rerank_candidates    매우 위험 - 바로 확인 score 91 |
| 2. embeddings cache     높음 - 우선 확인 score 84      |
| 3. /v1/search p95       보통 - 증상 있으면 확인 score 79 |
+------------------------------------------------------+
| 코드 후보: 높을수록 의심 | Issue annotation panel      |
| Route latency summary     | Markdown export action     |
+------------------------------------------------------+
```

동작:
- CPU, P95, Peak alloc, issue, hot_score 같은 전문용어에는 `?` hover 도움말을 제공한다.
- `score`와 `hot_score`는 좋은 점수가 아니며, 높을수록 위험하거나 먼저 확인해야 한다는 안내를 Overview 상단에 고정 노출한다.
- KPI는 Streamlit metric card로 보여주고, issue/code/route 상세 영역은 bordered container로 묶어 시각적 그룹을 유지한다.
- 문제 후보 표에는 원본 `issue_kind`를 유지하면서 쉬운 이름, `score 해석`, "먼저 보는 이유"를 함께 표시한다.
- 코드 후보 표에는 `hot_score 해석`을 함께 표시한다.
- 원본 상세 정보는 접기/펼치기 영역에 유지해 정보량을 줄이지 않는다.
- Top issues 표에는 `issue_key`, `pinned`, `annotation_status`, `annotation_note`가 함께 노출된다.
- 선택한 issue는 note/status/labels/pinned를 편집할 수 있다.
- Markdown export 버튼은 선택된 baseline과 compare summary를 포함한 report artifact를 생성한다.
- symbol data가 비어 있어도 issues와 export 영역은 유지된다.

---

## 화면 2. Code Map

목적:
- 코드 flow와 병목을 같이 보기
- API route를 선택해 해당 요청에서 연결되는 코드 흐름을 강조한다

표현:
- 노드 색: hot_score. 빨강/주황일수록 병목 후보
- 노드 테두리 굵기: hot_score 또는 선택 API와의 관련도
- 노드 모양: route/function/class/method 종류별 variation
- 점선 테두리: 최근 변경
- edge 색: 연결 구간의 edge 의심도
- edge 굵기: 연결된 노드의 hot_score와 runtime sample 관측 빈도
- edge label: import / static_call / route_to_handler / runtime_flow
- `API route focus` 선택 시 해당 route의 profile stack에서 관측된 노드와 edge를 강조한다.
- `Graph edge details`는 edge 의심도와 runtime sample 수를 표로 보여준다.

---

## 화면 3. Flame

목적:
- hot path drill-down

표현:
- icicle/sunburst 기반 flame-like view
- profile kind(cpu/wall/alloc) 선택
- route filter
- raw sample table
- `profile kind`에는 cpu/wall/alloc 차이를 설명하는 도움말을 둔다.

---

## 화면 4. Line & Memory

목적:
- line hotspot / memory spike / leak risk 확인

표현:
- line scatter
- file filter
- memory issue table
- leak risk only toggle
- file filter와 leak risk only에는 목적을 설명하는 도움말을 둔다.

동작:
- file filter는 scatter와 issue table을 같이 좁힌다.
- leak risk only가 켜지면 leak_score가 있는 line과 leak_risk issue만 보여준다.

---

## 화면 5. Compare

목적:
- baseline 대비 회귀를 빠르게 확인

표현:
- summary cards
- symbol delta bar chart
- issue delta table
- regression only toggle
- baseline, delta, regression에는 도움말을 둔다.

동작:
- regression only가 켜지면 hot_score delta나 issue score가 악화된 항목만 보여준다.
- summary card의 delta 값은 기준 run 대비 변화량임을 설명한다.

---

## 화면 6. Live Test

목적:
- 저장된 테스트 결과만 보는 것이 아니라 실행 중인 서버에 요청을 보내 동적으로 병목을 찾는다.
- 반복 요청으로 route별 P95, 실패, regression issue를 새 run으로 만든다.
- 생성된 run을 Overview와 Compare에서 바로 이어서 분석한다.

구성:

```text
+------------------------------------------------------+
| Live Test                                            |
| 실행 중인 서버에 반복 요청을 보내 새 run 생성         |
+------------------------------------------------------+
| live base URL       | live default method            |
| live request paths  | live repeat / timeout          |
| live baseline run   | live run id / scenario         |
+------------------------------------------------------+
| Run live test                                       |
+------------------------------------------------------+
| 최근 Live Test 결과: requests / attempts / routes / issues |
+------------------------------------------------------+
```

동작:
- API 모드에서만 활성화한다. Local 모드에서는 안내 메시지를 보여준다.
- `live request paths`는 한 줄에 하나씩 받으며, `POST /path`처럼 줄별 method override를 허용한다.
- 제출 시 `/scenarios/replay`를 호출하고 route metric, profile sample, issue artifact를 저장한다.
- baseline run이 선택되면 route P95가 나빠진 항목을 `request_regression` issue로 만든다.
- 생성된 run은 사이드바의 current run으로 자동 전환된다.

---

## UX 원칙

1. 상단 5초 안에 “무엇이 문제인지” 보여준다.
2. 모든 차트는 drill-down 경로를 제공한다.
3. profiler 원본 artifact 링크를 항상 남긴다.
4. 정적 구조와 동적 issue를 분리하지 않고 겹쳐 보여준다.
5. 화면 선택 가이드는 “질문 → 탭 → 확인할 근거” 순서로 설명한다.
