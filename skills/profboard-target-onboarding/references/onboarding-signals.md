# Onboarding Signals

Use these cues to discover how a target project should be connected to ProfBoard.

## Python web stacks

### FastAPI / Starlette

- Look for `FastAPI(`, `APIRouter`, `include_router`, `@app.get`, `@app.post`, `@router.get`, and `@router.post`.
- Common entry points: `app/main.py`, `main.py`, `src/main.py`, `app.py`.
- Prefer `managed_server` when `uvicorn ...:app` is obvious and the app exposes a healthcheck route.
- Prefer `asgi_replay` only when dependency override points are obvious and stable.

### Django

- Look for `manage.py`, `settings.py`, `urls.py`, `views.py`, `ASGI_APPLICATION`, and `WSGI_APPLICATION`.
- Use `pytest-django` or the project test command when it already exists.
- Prefer `managed_server` unless the project already has a clear test client or in-process harness.

### Flask

- Look for `Flask(__name__)`, `create_app`, `@app.route`, `wsgi.py`, and factory patterns.
- Prefer `managed_server` first; only use in-process replay when the app factory and fixture hooks are obvious.

## Execution cues

- Test command signals: `pytest.ini`, `pyproject.toml`, `tox.ini`, `noxfile.py`, `conftest.py`, `tests/`.
- DB/setup signals: `docker-compose.yml`, `Dockerfile`, `alembic.ini`, `migrations/`, `scripts/reset_test_db.py`, `scripts/seed_test_data.py`.
- Env signals: `.env.example`, `.env.template`, config modules, README setup snippets.
- API route signals: router modules, controller/view modules, URL maps, OpenAPI files.

## Files to create

- `.profboard/project.yml` for project-level discovery notes and canonical commands.
- `.profboard/scenarios/api_smoke.yml` for representative HTTP replay.
- `.profboard/scenarios/pytest_profile.yml` for test-suite profiling.
- `.profboard/scenarios/asgi_replay.yml` only when in-process replay is safe to express.

## Keep stable

- Use absolute paths in generated scenario files.
- Keep scenario IDs short and deterministic.
- Do not copy secrets into any generated file.
- Write unknowns down instead of inferring them from README prose.
