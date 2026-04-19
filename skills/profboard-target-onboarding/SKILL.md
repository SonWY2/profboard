---
name: profboard-target-onboarding
description: "Inspect a target project, discover API/test entrypoints and execution setup, and generate `.profboard/` project and scenario files for ProfBoard. Use when onboarding a new project for ProfBoard, extracting routes, pytest commands, server start commands, healthchecks, DB seed/reset steps, or creating `api_smoke.yml`, `pytest_profile.yml`, or `asgi_replay.yml`."
---

# ProfBoard Target Onboarding

Turn an unfamiliar project into ProfBoard-ready files.

## Workflow

1. Recon the project surface quickly.
   - Prefer `rg --files` and targeted `rg` queries.
   - Look for package manifests, entry points, router declarations, test folders, `docker-compose.yml`, `.env.example`, migration folders, and seed/reset scripts.
   - Use [onboarding signals](references/onboarding-signals.md) for stack fingerprints and file cues.

2. Pick the least fragile execution mode.
   - Use `external_http` when a server already exists or should stay outside ProfBoard.
   - Use `managed_server` when a start command and healthcheck are clear.
   - Use `asgi_replay` only when the project is Python-based and dependency overrides are obvious.
   - If the project is ambiguous, record the ambiguity instead of guessing.

3. Write `.profboard/project.yml`.
   - Record the project root, detected stack, chosen mode, entrypoint, test command, server command, healthcheck, setup commands, and env var names.
   - Keep secrets out. Reference values by env var name only.
   - Record unknowns explicitly so the user can review them.

4. Write scenario files.
   - Create `.profboard/scenarios/api_smoke.yml` for representative API routes.
   - Create `.profboard/scenarios/pytest_profile.yml` when the test suite itself is the analysis target.
   - Create `.profboard/scenarios/asgi_replay.yml` only when dependency overrides are easy to express.
   - Keep IDs stable, use absolute paths, start with a small repeat count, and add warmup only when the target is noisy.
   - Start from the matching file in `templates/` and replace placeholders with detected values.

5. Validate before handing off.
   - Check each generated scenario with ProfBoard's scenario validation endpoint when available.
   - Confirm the command, route, and env selection are specific enough to replay without more guessing.
   - If a server or DB setup step is still unclear, stop after writing the files and call out the gap.

## Output

- `.profboard/project.yml`
- `.profboard/scenarios/api_smoke.yml`
- `.profboard/scenarios/pytest_profile.yml`
- optional `.profboard/scenarios/asgi_replay.yml`

## Templates

Use the matching file from `templates/` as the first draft when writing `.profboard/` files.

## Handoff

Report the chosen mode, the generated files, and any unresolved setup items.
