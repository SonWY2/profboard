# 01. 아키텍처

## 목표

`uvicorn`으로 구동되는 Python 서비스/모듈에 대해 다음을 한 화면에서 보게 하는 것이 목표입니다.

- route별 느린 경로
- function/line hotspot
- memory spike / leak risk
- 코드 구조 맵 위에 실제 runtime issue overlay
- baseline 대비 regression 비교

핵심은 **profiler를 새로 만드는 것**이 아니라,
**여러 profiler 산출물을 공통 스키마로 정규화해서 대시보드로 통합**하는 것입니다.

---

## 상위 구조

```text
[코드 변경]
   │
   ├─ 정적 분석(AST)
   │   ├─ route map
   │   ├─ import graph
   │   └─ function graph
   │
   ├─ 시나리오 실행
   │   ├─ smoke
   │   ├─ benchmark
   │   └─ request replay
   │
   └─ profiler adapters
       ├─ py-spy
       ├─ pyinstrument
       ├─ VizTracer
       ├─ Scalene
       ├─ Memray
       └─ Pyroscope(optional)
                │
                ▼
         [정규화 스키마]
                │
                ▼
          [Run Store]
                │
                ▼
         [Dashboard + API]
```

---

## 설계 원칙

### 1. raw artifact 보존
기존 profiler의 원본 결과를 절대 버리지 않습니다.

예:
- `pyspy.speedscope.json`
- `pyinstrument.json`
- `viztracer.json`
- `scalene.json`
- `memray.bin`
- `memray-flamegraph.html`

이후 parser/정규화 로직이 바뀌어도 재처리가 가능해야 합니다.

### 2. UI는 공통 스키마만 바라보기
UI가 profiler별 포맷을 직접 알면 확장이 어렵습니다.

좋은 구조:
```text
profiler output -> adapter -> normalized json -> UI
```

나쁜 구조:
```text
UI -> py-spy json 직접 읽기
UI -> scalene json 직접 읽기
```

### 3. 한 run에 모든 profiler를 동시에 켜지 않기
오버헤드가 섞이면 결과 해석이 어려워집니다.

권장:
- CPU: py-spy 또는 Austin
- wall/request: pyinstrument
- async timeline: VizTracer
- line/memory: Scalene
- allocation/leak: Memray

### 4. 정적 분석 + 동적 분석 overlay
정적 분석은 “가능한 구조”, 동적 분석은 “실제로 뜨거운 경로”입니다.

둘을 합쳐야 아래가 가능합니다.

```text
[정적 코드맵]
  app/main.py -> service/search.py -> repo/vector.py

[동적 overlay]
  service/search.py::rerank_candidates  hot_score=91
  repo/vector.py::fetch_embeddings      p95 regression +42ms
```

---

## 권장 run 디렉터리

```text
runs/<run_id>/
├─ meta.json
├─ normalized/
│  ├─ summary.json
│  ├─ symbols.json
│  ├─ edges.json
│  ├─ symbol_metrics.json
│  ├─ line_metrics.json
│  ├─ profile_samples.json
│  └─ issues.json
└─ artifacts/
   ├─ pyspy/
   ├─ pyinstrument/
   ├─ viztracer/
   ├─ scalene/
   └─ memray/
```

---

## 화면별 목적

### Overview
- 지금 가장 먼저 볼 문제 5개
- route p95 / CPU / alloc top
- regression summary

### Code Map
- 모듈/함수 노드
- hot_score에 따른 색상
- 변경 파일 강조

### Flame
- CPU hot path
- stack depth별 drill-down

### Line & Memory
- line hotspot
- memory spike
- leak risk

### Compare
- main/latest baseline vs current branch
- function delta
- line delta
- route delta

---

## 추천 확장 순서

```text
v0.1  : demo + static analyzer + compare UI
v0.2  : py-spy ingest
v0.3  : pyinstrument request ingest
v0.4  : VizTracer / Scalene / Memray ingest
v0.5  : watch mode + baseline auto select
v0.6  : CI artifact import + PR summary
```
