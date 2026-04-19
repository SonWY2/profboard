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

## 7. 외부 프로젝트를 ProfBoard로 붙이는 가장 쉬운 순서

가장 자주 쓰는 흐름만 순서대로 적었습니다.

0. 타깃 프로젝트 안에서 `profboard-target-onboarding` skill로 `.profboard/` 결과를 먼저 만듭니다.

이 skill은 처음 보는 프로젝트를 훑어서 ProfBoard가 읽을 수 있는 실행 계획과 시나리오 파일을 만들어 줍니다. 타깃 프로젝트 루트에서 실행하고, 찾은 결과는 그 프로젝트 내부의 `.profboard/` 아래에 남깁니다.

생성 목표는 보통 다음과 같습니다.

- `.profboard/project.yml`
- `.profboard/scenarios/api_smoke.yml`
- `.profboard/scenarios/pytest_profile.yml`
- 필요할 때만 `.profboard/scenarios/asgi_replay.yml`

skill이 확인하는 대표 항목은 다음과 같습니다.

- 프레임워크와 앱 진입점
- API route 후보
- pytest 명령 후보
- 서버 시작 명령과 healthcheck
- DB seed/reset 후보
- 필요한 env 이름

실행 후에는 확실하지 않은 항목을 TODO로 남기고, 임의로 secrets나 DB reset을 확정하지 않습니다. 예를 들면 다음처럼 결과를 남깁니다.

```text
Detected framework: FastAPI
Detected app import: app.main:app
Detected routes: 5
Generated:
- .profboard/project.yml
- .profboard/scenarios/api_smoke.yml
- .profboard/scenarios/pytest_profile.yml
Manual review needed:
- DB seed command not confirmed
- Auth header not configured
```

1. 타깃 프로젝트를 별도 디렉터리에 클론하고, 그 프로젝트의 venv에서 테스트가 도는지 먼저 확인합니다.

```bash
mkdir -p /mnt/d/workspace/_external
git clone https://github.com/pallets/itsdangerous.git /mnt/d/workspace/_external/itsdangerous
cd /mnt/d/workspace/_external/itsdangerous
python3 -m venv .venv
.venv/bin/pip install -e . pytest freezegun
TMPDIR=/tmp .venv/bin/python -m pytest -q --capture=no
```

이 단계는 **클론한 프로젝트 자체의 테스트**를 확인하는 절차입니다. ProfBoard가 대신 프로젝트 테스트를 돌려주지는 않으며, 타깃 프로젝트는 보통 자기 venv에서 실행하는 것이 안전합니다.

2. ProfBoard 백엔드와 Streamlit을 켭니다.

```bash
uvicorn backend.app.main:app --reload --port 8010
streamlit run frontend/streamlit_app.py
```

3. 정적 분석을 먼저 돌려서 코드 구조를 확인합니다.

```bash
curl -X POST http://127.0.0.1:8010/analyze/static \
  -H "Content-Type: application/json" \
  -d '{
    "module_path": "/mnt/d/workspace/_external/itsdangerous",
    "run_id": "itsdangerous_static"
  }'
```

4. UI에서 결과를 봅니다.

Streamlit 사이드바에서 `API` 모드를 유지하고, `current run`에서 `itsdangerous_static` 같은 run을 선택한 뒤 `Code Map`, `Overview`, `Compare` 탭을 확인합니다.

5. profiler artifact가 이미 있으면 ingest합니다.

```bash
curl -X POST http://127.0.0.1:8010/profiles/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "profiler": "py-spy",
    "artifact_path": "/abs/path/profile.speedscope.json",
    "run_id": "external_pyspy_run",
    "route": "/v1/search",
    "method": "GET"
  }'
```

`route`와 `method`는 선택 필드입니다. 알 때만 넣으면 되고, 없으면 ProfBoard가 raw artifact와 target 응답에서 가능한 만큼만 추론합니다.

6. Memray는 `/profiles/ingest`가 아니라 `/profiles/memray/run`을 사용합니다.

`project_root`를 생략하면 현재 작업 디렉터리 `.`를 기준으로 처리합니다. `cwd`는 `project_root` 기준 상대 경로로 쓸 수 있습니다.

```bash
curl -X POST http://127.0.0.1:8010/profiles/memray/run \
  -H "Content-Type: application/json" \
  -d '{
    "command": "python -m pytest -q tests/test_suite.py",
    "project_root": "/mnt/d/workspace/_external/itsdangerous",
    "cwd": "tests",
    "run_id": "itsdangerous_memray_001",
    "label": "itsdangerous memray capture",
    "scenario": "itsdangerous_smoke",
    "target": "pytest -q tests/test_suite.py",
    "route": "/v1/search",
    "method": "GET",
    "generate_flamegraph": true
  }'
```

이 호출은 `memray run -> memray stats --json -> optional flamegraph` 순서로 동작합니다. 결과 `status`는 `created` 또는 `failed`일 수 있고, 실패해도 가능한 artifact와 manifest는 남습니다. `returncode`, `manifest_path`, `capture_path`, `artifact_path`를 같이 보면 됩니다.

7. 실행 중인 서버를 붙잡아 live attach를 하려면 `/profiles/attach`를 씁니다.

```bash
curl -X POST http://127.0.0.1:8010/profiles/attach \
  -H "Content-Type: application/json" \
  -d '{
    "profiler": "py-spy",
    "pid": 12345,
    "run_id": "search_pyspy_live_001",
    "label": "search live attach",
    "scenario": "search_smoke",
    "route": "/v1/search",
    "method": "GET",
    "duration_seconds": 30,
    "execute": true
  }'
```

`py-spy`가 가장 안정적인 기준 attach 경로입니다. `austin`과 `viztracer`는 이 MVP에서 실험적 attach로 취급합니다.

8. 반복 요청이나 벤치마크는 `/scenarios/replay`와 `/scenario-groups/run`으로 묶습니다.

요청 단위로 `route`를 직접 넣을 수 있고, 예제 FastAPI 앱처럼 `X-ProfBoard-Route` 헤더를 내보내면 그 값이 우선 사용됩니다.

```bash
curl -X POST http://127.0.0.1:8010/scenarios/replay \
  -H "Content-Type: application/json" \
  -d '{
    "base_url": "http://127.0.0.1:8000",
    "run_id": "search_replay_001",
    "label": "search replay",
    "scenario": "search_smoke",
    "requests": [
      {
        "name": "search",
        "method": "GET",
        "path": "/v1/search?q=test",
        "route": "/v1/search"
      }
    ]
  }'
```

scenario-group를 쓰면 warmup, repeat, aggregate가 한 번에 정리됩니다.

타깃 프로젝트에서 만든 `.profboard/project.yml`과 scenario 파일은 여기서 입력으로 사용합니다. skill로 만들어 둔 파일을 그대로 붙여 넣는 것이 가장 안전합니다.

```bash
curl -X POST http://127.0.0.1:8010/scenario-groups/run \
  -H "Content-Type: application/json" \
  -d '{
    "scenario_path": "/abs/path/itsdangerous_profile.yml"
  }'
```

Memray child가 실패해도 group 전체가 바로 중단되지는 않습니다. `child_run_statuses`와 aggregate run의 `run_status`를 같이 확인하면 됩니다.

9. UI에서 라이브 테스트를 실행합니다.

Streamlit 사이드바에서 `mode`가 `API`인지 확인하고 `Live Test` 탭을 연 뒤, `live base URL`, `live request paths`, `live repeat`, `live baseline run`을 차례대로 설정해서 `Run live test`를 누릅니다. 처음에는 `live repeat`를 5~10회 정도로 두는 것이 무난합니다. `live request paths`에는 `/health`, `/api/items`, `POST /api/search`처럼 한 줄에 하나씩 적습니다.

실행이 끝나면 생성된 run이 자동으로 선택됩니다. `Overview`에서 느린 route와 issue를 보고, `Compare`에서 baseline 대비 나빠진 항목을 확인합니다.

## 8. 빠른 체크

- `runs가 없습니다` 경고가 보이면 먼저 데모 데이터를 생성합니다.
- `PROFBOARD_STREAMLIT_BACKEND`를 설정하면 Streamlit이 지정된 백엔드로 API 호출을 보냅니다.
- 브라우저 스모크가 실패하면 `python -m playwright install chromium`을 다시 실행합니다.
- 로컬 모드가 필요하면 Streamlit 사이드바에서 `Local`을 선택합니다.
- route metrics가 비어 있으면 request에 `route`를 넣었는지, 아니면 target app이 `X-ProfBoard-Route`를 내보내는지 확인합니다.
- Memray run이 `failed`로 끝나도 `artifact_path`와 `manifest_path`를 먼저 확인합니다.

## 9. 참고 파일

- [README.md](/mnt/d/workspace/profboard-mvp/README.md)
- [docs/02_api_spec.md](/mnt/d/workspace/profboard-mvp/docs/02_api_spec.md)
- [docs/06_integration_plan.md](/mnt/d/workspace/profboard-mvp/docs/06_integration_plan.md)
- [docs/07_scenario_groups_and_target_onboarding.md](/mnt/d/workspace/profboard-mvp/docs/07_scenario_groups_and_target_onboarding.md)
- [backend/app/services/memray_profile_runner.py](/mnt/d/workspace/profboard-mvp/backend/app/services/memray_profile_runner.py)
- [backend/app/utils/fastapi_route_context.py](/mnt/d/workspace/profboard-mvp/backend/app/utils/fastapi_route_context.py)
- [tests/test_memray_profile_runner.py](/mnt/d/workspace/profboard-mvp/tests/test_memray_profile_runner.py)
- [tests/test_scenario_group_runner.py](/mnt/d/workspace/profboard-mvp/tests/test_scenario_group_runner.py)
