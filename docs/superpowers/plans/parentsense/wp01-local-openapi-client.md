# WP01 Typed Pi API and Generated Console Client Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Student Console calls the Pi backend only through a client generated from the backend's OpenAPI document, with no hand-written request code or response types.

**Architecture:** Every FastAPI route gets a declared response type (the existing `TypedDict`s in `backend/models.py` and pydantic models). A script exports `frontend/openapi.json` without starting the server. `@hey-api/openapi-ts` generates `frontend/src/client/` (fetch client, types, SDK, TanStack Query options). The app's query hooks wrap the generated query options; a lint rule bans `fetch(` elsewhere. A GitHub Actions workflow runs every check and fails on a stale client.

**Tech Stack:** FastAPI, pydantic v2 `TypedDict` support, `@hey-api/openapi-ts` (pin an exact version at least two weeks old), TanStack Query 5, vitest, GitHub Actions.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §9.7. Current API: `backend/API.md`. Index: `docs/superpowers/plans/2026-11-30-parentsense-plan.md`.

**Owns:** `backend/main.py` (route signatures only), `backend/models.py` (missing `TypedDict` fields only), `backend/openapi.py`, `tests/test_openapi.py`, `frontend/openapi.json`, `frontend/openapi-ts.config.ts`, `frontend/src/client/**` (generated), `frontend/src/lib/{api,queries,types}.ts`, the pages and components whose imports change, `frontend/eslint.config.js`, `frontend/package.json`, `.github/workflows/ci.yml`.

**Checks:** backend suite, `pyright -p backend` (0 errors), `npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend test && npm --prefix frontend run check:api`.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- **No behaviour change.** Every route returns the same JSON as before. FastAPI validates and filters responses against the declared type, so a key missing from a `TypedDict` would silently disappear: Task 1's golden test guards this.
- Exceptions stay outside the generated client and are listed in `frontend/src/lib/api.ts`: `GET /api/vision/preview.mjpeg` (MJPEG), `GET /api/export` (CSV download URL), `/api/live` and `/api/vision/pc-camera` (WebSockets).

## Review Focus

- `/api/state` carries optional sections (`chair`, `vision_runtime`, hardware parts). A `TypedDict` that marks them required makes FastAPI reject a real response with a 500. Task 1 runs the golden comparison in both simulator mode and with a chair adapter fake, so both shapes are covered.

---

### Task 1: Declare a response type on every JSON route

**Files:**
- Modify: `backend/main.py` (each `@application.*` route: add a return annotation or `response_model=`), `backend/models.py` (complete `RuntimeState` and any other `TypedDict` with the keys the runtime actually returns; use `NotRequired[...]` for optional sections)
- Test: `tests/test_openapi.py`

**Interfaces:**
- Produces: `app.openapi()` where every JSON operation has a non-empty `200` schema.

- [ ] **Step 1: Write the failing tests** in `tests/test_openapi.py` (reuse the `create_app(..., background=False)` and env patching pattern from `tests/test_api.py`):
  - `test_every_json_route_declares_a_response`: for each path and method in `app.openapi()["paths"]`, except the exceptions list, the `200` (or `201`) response has `content["application/json"]["schema"]` that is not `{}`.
  - `test_state_and_lists_unchanged`: capture `/api/state`, `/api/settings`, `/api/sessions`, `/api/events`, `/api/history?minutes=5`, `/api/metrics`, `/api/vision/status` JSON **before** your change (commit the captures as `tests/fixtures/openapi_golden/*.json` in this step, with volatile values such as timestamps replaced by a placeholder by a helper `_stable(obj)`), and assert the same key sets and values after.
- [ ] **Step 2: Run** `uv run --project backend --locked python -m unittest tests.test_openapi -v`. Expected: the first test FAILS (empty schemas); the golden test passes.
- [ ] **Step 3: Implement** the annotations. Prefer return annotations (`async def state() -> RuntimeState:`). Where a route returns a pydantic model's `model_dump()`, return the model and annotate it.
- [ ] **Step 4: Run** the new tests, the full backend suite and pyright. Expected: PASS, 0 errors.
- [ ] **Step 5: Commit** `feat(api): declare response types on every Pi backend route`

### Task 2: Export the OpenAPI document without a server

**Files:**
- Create: `backend/openapi.py`, `frontend/openapi.json` (generated)
- Test: `tests/test_openapi.py` (add)

**Interfaces:**
- Produces: `uv run --project backend --locked python -m backend.openapi frontend/openapi.json` writes the document with sorted keys, 2-space indent, trailing newline. It builds the app with `create_app(db_path=":memory:", mode="demo", background=False)` and `HARDWARE_PROFILE=none`, so it touches no hardware and no network.

- [ ] **Step 1: Write the failing test** `test_committed_openapi_is_fresh`: export to a temp file and compare with `frontend/openapi.json`.
- [ ] **Step 2: Run** it. Expected: FAIL (file missing).
- [ ] **Step 3: Implement** `backend/openapi.py` (`def export(path: Path) -> None` plus `if __name__ == "__main__"`), then run it.
- [ ] **Step 4: Run** the test. Expected: PASS.
- [ ] **Step 5: Commit** `feat(api): export the Pi backend OpenAPI document`

### Task 3: Generate the Console client

**Files:**
- Create: `frontend/openapi-ts.config.ts`, `frontend/src/client/**` (generated, committed)
- Modify: `frontend/package.json` (devDependency `@hey-api/openapi-ts` exact version; scripts `"gen:api": "openapi-ts"` and `"check:api": "openapi-ts && git diff --exit-code -- src/client"`)
- Test: `frontend/src/lib/client.test.ts`

**Interfaces:**
- Produces: generated SDK functions named from FastAPI operation ids, types such as `RuntimeState`, and TanStack Query helpers (`*Options`, `*Mutation`). Configure: `input: "openapi.json"`, `output: "src/client"`, plugins `@hey-api/client-fetch`, `@hey-api/typescript`, `@hey-api/sdk`, `@tanstack/react-query`. Base URL `""` (paths already start with `/api`).
- Also set stable operation ids in FastAPI (`generate_unique_id_function=lambda route: route.name`) in `create_app`, so SDK names read `state`, `patchSettings`, `control`, not `state_api_state_get`. Re-export the document after this change.
- Produces: `frontend/src/lib/api.ts` keeps `ApiError` and `exportUrl()` and adds `configureClient()`, which sets `cache: "no-store"` and an error interceptor that turns a non-2xx response into `ApiError(message, status)` with FastAPI's `detail` as the message (today's behaviour). The generic `api<T>()` is removed in Task 4.

- [ ] **Step 1: Write the failing test** `client.test.ts`: stub `fetch` to return `{ detail: "nope" }` with status 500 for `POST /api/control`; calling the generated `control({ body: { action: "start" } })` after `configureClient()` rejects with an `ApiError` whose `status === 500` and `message === "nope"`.
- [ ] **Step 2: Run** `npm --prefix frontend test -- client`. Expected: FAIL.
- [ ] **Step 3: Implement** the config, run `npm --prefix frontend run gen:api`, write `configureClient()`, call it in `main.tsx`.
- [ ] **Step 4: Run** the test and `npm --prefix frontend run typecheck`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): generate the Pi API client from OpenAPI`

### Task 4: Move every call site to the generated client

**Files:**
- Modify: `frontend/src/lib/queries.ts` (wrap generated `*Options`/`*Mutation`, keep the app's hook names and polling intervals), `frontend/src/lib/types.ts` (delete every type the generator now provides; re-export generated ones under the old names only where it keeps diffs small; keep UI-only types), `frontend/src/lib/api.ts` (remove `api<T>()`), `frontend/src/pages/SessionSummaryPage.tsx` and any other file that calls `api(` or `fetch(`, `frontend/eslint.config.js`
- Test: existing `src/**/*.test.tsx` (they stub `fetch`, so they keep working), plus `frontend/src/lib/lint-fetch.test.ts`

**Interfaces:**
- Consumes: Task 3's SDK and `configureClient()`.
- Produces: an ESLint rule (`no-restricted-syntax` on `CallExpression[callee.name='fetch']`) that errors outside `src/client/**`, `src/lib/api.ts`, the PC-camera WebSocket module and test files.

- [ ] **Step 1: Write the failing test** `lint-fetch.test.ts`: run ESLint's Node API on an in-memory file `src/pages/Bad.tsx` containing `fetch('/api/state')` and assert one error from the restricted-syntax rule.
- [ ] **Step 2: Run** it. Expected: FAIL (no rule yet).
- [ ] **Step 3: Implement** the rule, then migrate call sites until `npm --prefix frontend run lint` is clean.
- [ ] **Step 4: Run** typecheck, lint, the whole vitest suite (192+ tests) and `npm --prefix frontend run build`. Expected: all PASS.
- [ ] **Step 5: Commit** `refactor(frontend): call the Pi backend only through the generated client`

### Task 5: CI workflow

**Files:**
- Create: `.github/workflows/ci.yml`

**Interfaces:**
- Produces: a workflow on `push` and `pull_request` with three jobs:
  - `backend`: setup uv, `uv sync --project backend --locked`, unittest discovery, `pyright -p backend`, `python -m backend.openapi /tmp/openapi.json && diff /tmp/openapi.json frontend/openapi.json`.
  - `contracts`: unittest discovery in `contracts/tests` and pyright (skipped with `if: hashFiles('contracts/pyproject.toml') != ''` until WP00 lands).
  - `frontend`: Node 24, `npm --prefix frontend ci`, `typecheck`, `lint`, `test`, `check:api`, `build`.

- [ ] **Step 1: Push the branch** and open the PR. Expected: the workflow runs.
- [ ] **Step 2: Make a deliberate stale-client change locally** (edit one route's response type without regenerating), push to a scratch branch, confirm the `backend` job fails on the diff, then delete the scratch branch.
- [ ] **Step 3: Confirm** all three jobs pass on the WP branch.
- [ ] **Step 4: Commit** `ci: run backend, contracts and frontend checks, and fail on a stale API client`
