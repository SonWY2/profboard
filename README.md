# ProfBoard MVP

로컬/개발환경에서 `uvicorn`으로 실행하는 Python 모듈을 대상으로,
여러 profiler 결과를 **공통 스키마로 정규화**해서 한 화면에서 비교/시각화하는 통합 대시보드의 MVP 패키지입니다.

이 패키지는 두 가지를 동시에 제공합니다.

1. **설계 문서 세트**
   - 아키텍처
   - API 명세
   - UI 명세
   - 정규화 스키마
   - 통합/확장 로드맵

2. **실행 가능한 코드 스켈레톤**
   - `FastAPI` 백엔드
   - `Streamlit` 대시보드
   - 정적 분석기(AST 기반)
   - run/file-system store
   - demo 데이터 생성기
   - profiler adapter 인터페이스 + 명령 템플릿

---

## 바로 실행

### 1) 의존성 설치
```bash
pip install -e .
```

### 2) 데모 run 생성
```bash
python scripts/generate_demo_run.py
```

### 3) 백엔드 실행
```bash
uvicorn backend.app.main:app --reload --port 8010
```

### 4) 프론트 실행
```bash
streamlit run frontend/streamlit_app.py
```

- 백엔드: `http://127.0.0.1:8010`
- 프론트: `http://127.0.0.1:8501`

### 5) 테스트
```bash
pytest -q
```

브라우저 스모크 테스트를 돌리려면 Playwright Chromium이 필요합니다.

```bash
python -m playwright install chromium
pytest -q tests/test_streamlit_browser_smoke.py
```

또는:

```bash
make browser-test
```

---

## 핵심 컨셉

```text
[정적 분석]
  - route map
  - import graph
  - function graph
          +
[동적 프로파일링 결과]
  - py-spy
  - pyinstrument
  - VizTracer
  - Scalene
  - Memray
  - Pyroscope(local, optional)
          ↓
[정규화 계층]
          ↓
[비교 중심 대시보드]
  - hot path
  - regression diff
  - line/memory hotspot
  - route-level issue board
```

---

## 현재 패키지에서 실제로 동작하는 부분

### 동작
- run 디렉터리 로딩
- 정적 코드맵 분석
- demo base/target 데이터 생성
- overview / code map / flame / compare 화면
- API로 runs, issues, compare 조회
- 로컬 파일 모드 또는 API 모드 대시보드

### 스켈레톤 수준
- 장기 히스토리 저장소 고도화

즉, **대시보드/스키마/저장구조/MVP 흐름은 동작**하고,
실 profiler 연동은 raw artifact ingest와 py-spy live attach부터 붙어 있습니다.

### 추가된 profiler ingest
- `py-spy` speedscope JSON -> CPU flame samples / symbol metrics
- `pyinstrument` JSON frame tree -> wall-clock samples / symbol metrics
- `VizTracer` trace JSON -> timeline samples / line metrics
- `Scalene` JSON -> line CPU/memory/leak metrics
- `Memray` stats JSON -> allocation samples / peak allocation metrics

Memray `.bin`은 먼저 JSON stats로 변환합니다.

```bash
memray stats --json -o memray.stats.json runs/<run_id>/artifacts/memray/memray.bin
```

Artifact ingest:

```bash
curl -X POST http://127.0.0.1:8010/profiles/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "profiler": "py-spy",
    "artifact_path": "/abs/path/profile.speedscope.json",
    "run_id": "search_pyspy_001"
  }'
```

Live attach plan 또는 실행:

```bash
curl -X POST http://127.0.0.1:8010/profiles/attach \
  -H "Content-Type: application/json" \
  -d '{
    "profiler": "py-spy",
    "pid": 12345,
    "run_id": "search_live_001",
    "duration_seconds": 30,
    "execute": true
  }'
```

---

## 추천 개발 순서

```text
1) demo로 UI/스키마 검증
2) 정적 분석 API로 실제 모듈 코드맵 확인
3) py-spy speedscope 결과 ingest 추가
4) pyinstrument / VizTracer / Scalene / Memray parser 추가
5) baseline diff / CI 연동 / watch mode 추가
```

---

## 실제 모듈 분석 예시

예시 앱은 `examples/fastapi_app/`에 들어 있습니다.

정적 분석만 먼저 해보려면:

```bash
curl -X POST http://127.0.0.1:8010/analyze/static \
  -H "Content-Type: application/json" \
  -d '{"module_path": "examples/fastapi_app", "run_id": "example_static_run"}'
```

---

## 디렉터리 구조

```text
profboard-mvp/
├─ backend/
│  └─ app/
├─ frontend/
├─ docs/
├─ examples/
├─ scripts/
├─ scenarios/
├─ runs/
└─ tests/
```

---

## 다음에 바로 붙이면 좋은 것

- `py-spy record --format speedscope` 결과 ingest
- `pyinstrument --renderer json`
- `viztracer --output_file`
- `scalene --json`
- `memray run` + `memray flamegraph`

관련 명세는 `docs/06_integration_plan.md`에 정리되어 있습니다.
