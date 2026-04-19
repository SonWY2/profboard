# ProfBoard MVP Usage

이 문서는 두 가지 흐름을 정리합니다.

1. ProfBoard MVP 자체를 실행하고 테스트하는 법
2. 외부 Python 프로젝트를 클론한 뒤 ProfBoard로 분석/검증하는 법

## 1. 설치

개발용 의존성까지 포함해서 설치합니다.

```bash
pip install -e ".[dev]"
```

런타임만 설치하려면 아래처럼 합니다.

```bash
pip install -e .
```

## 2. 데모 데이터 생성

UI를 바로 보기 위해 데모 run을 생성합니다.

```bash
python scripts/generate_demo_run.py
```

## 3. 백엔드 실행

FastAPI 백엔드를 실행합니다.

```bash
uvicorn backend.app.main:app --reload --port 8010
```

기본 주소는 `http://127.0.0.1:8010` 입니다.

## 4. 프론트 실행

Streamlit 대시보드를 실행합니다.

```bash
streamlit run frontend/streamlit_app.py
```

기본 주소는 `http://127.0.0.1:8501` 입니다.

프론트는 기본적으로 API 모드를 사용하며, 필요하면 사이드바에서 Local 모드로 바꿀 수 있습니다.

## 5. 테스트 실행

전체 테스트를 실행합니다.

```bash
pytest -q
```

브라우저 스모크 테스트를 실행하려면 Playwright Chromium이 필요합니다.

```bash
python -m playwright install chromium
pytest -q tests/test_streamlit_browser_smoke.py
```

또는 Makefile을 사용할 수 있습니다.

```bash
make browser-test
```

## 6. 자주 쓰는 검증 흐름

1. 데모 run 생성
2. 백엔드 실행
3. 프론트 실행
4. `pytest -q`로 단위/통합 테스트 확인
5. `pytest -q tests/test_streamlit_browser_smoke.py`로 실제 브라우저 상호작용 확인

## 7. 클론한 프로젝트 대상으로 테스트하기

외부 프로젝트를 ProfBoard에 걸려면, 먼저 그 프로젝트를 별도 위치에 클론합니다.

예시로 `pallets/itsdangerous`를 사용합니다.

```bash
mkdir -p /mnt/d/workspace/_external
git clone https://github.com/pallets/itsdangerous.git /mnt/d/workspace/_external/itsdangerous
cd /mnt/d/workspace/_external/itsdangerous
python3 -m venv .venv
.venv/bin/pip install -e . pytest freezegun
TMPDIR=/tmp .venv/bin/python -m pytest -q --capture=no
```

위 명령은 **클론한 프로젝트 자체의 테스트**를 실행하는 절차입니다. ProfBoard가 대신 프로젝트 테스트를 돌려주지는 않으며, 타깃 프로젝트는 보통 자기 venv에서 실행하는 것이 안전합니다.

그 다음 ProfBoard 쪽에서 그 프로젝트를 분석합니다.

### 정적 분석

클론한 프로젝트 루트 경로를 `module_path`로 넘깁니다.

```bash
curl -X POST http://127.0.0.1:8010/analyze/static \
  -H "Content-Type: application/json" \
  -d '{
    "module_path": "/mnt/d/workspace/_external/itsdangerous",
    "run_id": "itsdangerous_static"
  }'
```

### ProfBoard UI에서 보기

1. 백엔드와 Streamlit을 ProfBoard 저장소에서 실행합니다.
2. Streamlit 사이드바에서 `API` 모드를 유지합니다.
3. `current run`에서 `itsdangerous_static` 같은 run을 선택합니다.
4. `Code Map`, `Overview`, `Compare` 탭에서 결과를 확인합니다.

### 프로파일링 데이터가 있는 외부 프로젝트

외부 프로젝트가 웹 서비스나 장기 실행 프로세스라면 profiler artifact를 만든 뒤 ProfBoard로 ingest할 수 있습니다.

```bash
curl -X POST http://127.0.0.1:8010/profiles/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "profiler": "py-spy",
    "artifact_path": "/abs/path/profile.speedscope.json",
    "run_id": "external_pyspy_run"
  }'
```

프로젝트가 실행 가능한 서버라면 `/profiles/attach`, 반복 테스트나 요청 재현이 가능하면 `/scenarios/replay`도 사용할 수 있습니다.

### UI에서 라이브 테스트 실행

backend와 frontend가 켜져 있고 테스트할 Python 웹 서버도 실행 중이라면 브라우저에서 다음 순서로 새 run을 만들 수 있습니다.

1. Streamlit 사이드바에서 `mode`가 `API`인지 확인합니다.
2. `Live Test` 탭을 엽니다.
3. `live base URL`에 테스트할 서버 주소를 입력합니다. 예: `http://127.0.0.1:8000`
4. `live request paths`에 확인할 경로를 한 줄에 하나씩 입력합니다. 예: `/health`, `/api/items`, `POST /api/search`
5. `live repeat`로 반복 횟수를 정합니다. 처음에는 5~10회가 적당합니다.
6. 이전 run과 비교하려면 `live baseline run`을 선택합니다.
7. `Run live test`를 누릅니다.

실행이 끝나면 생성된 run이 자동으로 선택됩니다. 이후 `Overview`에서 느린 route와 issue를 보고, `Compare`에서 baseline 대비 나빠진 항목을 확인합니다.

## 8. 문제 해결

- `runs가 없습니다` 경고가 보이면 먼저 데모 데이터를 생성합니다.
- `PROFBOARD_STREAMLIT_BACKEND`를 설정하면 Streamlit이 지정된 백엔드로 API 호출을 보냅니다.
- 브라우저 스모크가 실패하면 `python -m playwright install chromium`을 다시 실행합니다.
- 로컬 모드가 필요하면 Streamlit 사이드바에서 `Local`을 선택합니다.

## 9. 참고 파일

- [README.md](/mnt/d/workspace/profboard-mvp/README.md)
- [Makefile](/mnt/d/workspace/profboard-mvp/Makefile)
- [tests/test_streamlit_e2e.py](/mnt/d/workspace/profboard-mvp/tests/test_streamlit_e2e.py)
- [tests/test_streamlit_browser_smoke.py](/mnt/d/workspace/profboard-mvp/tests/test_streamlit_browser_smoke.py)
