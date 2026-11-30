# WP03 Assignments on the Edge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Pi runs assignments on its own: the §3.2 state machine, a per-second evidence ledger, the window lock, the Console PIN and the local API, with assignments loaded from a JSON fixture until the cloud bridge (WP07) exists.

**Architecture:** A new package `backend/parentsense/`. Pure parts (state machine, ledger, lock rules) take inputs and the time as arguments and never read the clock, like the engine components in `backend/core/`. `ParentSenseRuntime` owns them, persists to its own tables in the backend's SQLite file, is ticked once per second by `Runtime.tick()` after `engine.step()`, and exposes a FastAPI router. One adapter, `ledger_input_from_state()`, is the only code that reads engine state.

**Tech Stack:** Python 3.11+, FastAPI, SQLite (WAL), `parentsense_contracts`, pyright strict, unittest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §3 (all), §6.1–§6.3, §6.5, §8.2 (comfort fields), §9.5, §9.6. Flows: `docs/ParentSense_User_Flows.md` Flow 1 steps 5–7, Flow 3. Index: `docs/superpowers/plans/2026-11-30-parentsense-plan.md`.

**Owns:** `backend/parentsense/**` (except `backend/parentsense/cloud/`, owned by WP07), `backend/main.py` (wiring and lock dependencies only), `backend/config.py` (`PARENTSENSE_*` settings), `frontend/openapi.json` and `frontend/src/client/**` (regenerated), `tests/test_ps_*.py`, `tests/fixtures/assignments_demo.json`, `backend/API.md` (new section).

**Depends on:** WP00 merged (contracts). WP01 merged for the OpenAPI export script; without it, do Task 1's export step once WP01 lands.

**Checks:** backend suite, pyright 0 errors, `tests/test_engine_golden.py` unchanged, `python -m backend.openapi /tmp/o.json && diff /tmp/o.json frontend/openapi.json`, frontend `check:api`.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- With `PARENTSENSE_ENABLED=false` (the default) nothing changes: no new routes, no lock, golden test identical.
- Components take `now: datetime` (UTC, aware) and never call `time.time()` or `datetime.now()`; only `ParentSenseRuntime` reads the clock.
- Time spent while the Pi clock isn't synced is still counted (durations are second ticks), but auto-start and `due_by` enforcement wait, and the window summary has `clock_unsynced = true`.
- **Ledger reading of §6.3 (decided by this plan):** a verdict covers the time after it only when the next check returns the same label within 120 s with no presence change and no `NO_PERSON`/`UNKNOWN` posture in between. Until then that time is `unverified/no_check` (provisional), and it's reclassified when the bracketing verdict arrives. Without verdicts (until WP09), all present time is `unverified/no_check`.
- **Unverified reason priority** for a present second without a covering verdict, first match wins: `lock_violation` (a violation in that second), `camera_moving`, `camera_dark`, `no_person_seen` (chair says occupied, camera sees nobody), `model_unknown` (posture `UNKNOWN` while the camera is still), `sensors_stale` (vision unavailable), `no_check`.
- **Lock and admin (decided by this plan):** during `ACTIVE`, `PAUSED` or `HANDIN_PENDING` the lock holds even with a valid admin session; admin unlock is refused with 423. Outside assignments, engine/device settings need an admin session only once a PIN is set (so today's Admin page keeps working until WP04 adds the PIN screen).

## Review Focus

Pinned in this WP: index items 1 (clock jump, Task 3), 2 (restart, Task 4) and 5 (two tabs, Task 7).

---

### Task 1: Freeze the local API

**Files:**
- Create: `backend/parentsense/__init__.py`, `backend/parentsense/views.py`, `backend/parentsense/api.py`
- Modify: `backend/main.py` (include the router when `PARENTSENSE_ENABLED`; the export script always includes it so the document is complete), `frontend/openapi.json`, `frontend/src/client/**`
- Test: `tests/test_ps_api_contract.py`

**Interfaces:**
- Produces (pydantic response models in `views.py`, all frozen):
  - `AssignmentView(Assignment)` plus `ledger: LedgerTotals | None`, `current: LiveStatus | None`
  - `LiveStatus`: `category: LedgerCategory`, `reason: UnverifiedReason | None`, `since: AwareDatetime`, `elapsed_seconds: int`, `remaining_seconds: int | None` (study block: `expected_minutes*60 - elapsed`; homework: until `due_by`)
  - `LedgerView`: `assignment_id`, `attempt`, `totals: LedgerTotals`, `runs: list[LedgerRun]`, `provisional_seconds: int`
  - `FamilyRulesView`: `rules: FamilyRules | None`, `locked: bool`, `paired: bool`
  - `GuardianView`: `rules: FamilyRules | None`, `active: AssignmentView | None`, `sharing_paused: bool`, `shares: list[str]` (human-readable lines of what the guardian sees, from the sharing rules in §9.1 "Sent when")
  - `PairingView`: `paired: bool`, `pin_set: bool`, `code: str | None`, `expires_at: AwareDatetime | None`, `household_name: str | None`, `student_name: str | None`
  - `PinRequest(pin: str = 6 digits)`, `AdminSession(expires_at: AwareDatetime)`
  - Routes (operation ids in parentheses, used by the generated client): `GET /api/assignments` (`listAssignments`) → `list[AssignmentView]`; `POST /api/assignments/{assignment_id}/seen|start|pause|resume|finish` (`markSeen`, `startAssignment`, `pauseAssignment`, `resumeAssignment`, `finishAssignment`) → `AssignmentView`; `GET /api/assignments/{assignment_id}/ledger` (`getLedger`) → `LedgerView`; `GET /api/family-rules` (`getFamilyRules`); `GET /api/guardian-view` (`getGuardianView`); `GET /api/pairing` (`getPairing`); `POST /api/admin/pin` (`setPin`) → 204; `POST /api/admin/unlock` (`adminUnlock`) → `AdminSession`
  - Error responses declared on each route: `404 {detail}`, `409 {detail}` (conflict), `423 {detail}` (locked), `429 {detail}` (PIN tries).
- In this task handlers raise `HTTPException(501)`.

- [ ] **Step 1: Write the failing test** `test_routes_in_openapi`: the exported document contains every route above with the listed operation id and a response schema named `AssignmentView`, `LedgerView`, etc.
- [ ] **Step 2: Run** `uv run --project backend --locked python -m unittest tests.test_ps_api_contract -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `views.py` and the 501 router; regenerate `frontend/openapi.json` and the client (`npm --prefix frontend run gen:api`).
- [ ] **Step 4: Run** the test, the backend suite and `npm --prefix frontend run typecheck`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): freeze the local assignment API` — push and tell the WP04 owner the API is frozen.

### Task 2: Store and fixture loader

**Files:**
- Create: `backend/parentsense/store.py`, `tests/fixtures/assignments_demo.json` (two assignments for `desk001`: a study block "Read chapter 3", 30 min, and homework "Math worksheet 4.2", 45 min, `handin_methods ["photo","mark_done"]`; times relative to a fixed date, documented in the file's README note in `backend/API.md`)
- Test: `tests/test_ps_store.py`

**Interfaces:**
- Produces: `class AssignmentStore` with `__init__(self, path: str | Path)` (own `sqlite3` connection, `journal_mode=WAL`, tables `ps_assignments(id TEXT PRIMARY KEY, body TEXT, state TEXT, updated_at TEXT)`, `ps_ledger(assignment_id TEXT, attempt INTEGER, snapshot TEXT, checkpoint_at TEXT, PRIMARY KEY (assignment_id, attempt))`, `ps_transitions(seq INTEGER PRIMARY KEY, assignment_id TEXT, attempt INTEGER, from_state TEXT, to_state TEXT, at TEXT, reason TEXT)`, `ps_kv(key TEXT PRIMARY KEY, value TEXT)`), and methods `upsert(a: Assignment) -> None`, `get(assignment_id: str) -> Assignment | None`, `all() -> list[Assignment]`, `record_transition(t: Transition) -> None`, `transitions(assignment_id: str) -> list[Transition]`, `save_ledger(assignment_id: str, attempt: int, snapshot: LedgerSnapshot, checkpoint_at: datetime) -> None`, `load_ledger(assignment_id: str, attempt: int) -> tuple[LedgerSnapshot, datetime] | None`, `get_kv(key: str) -> str | None`, `set_kv(key: str, value: str) -> None`, `close() -> None`.
- Produces: `def load_fixture(store: AssignmentStore, path: Path) -> int` (validates each item as `Assignment`, upserts, returns the count; an invalid file raises `ValueError` naming the item index).
- `Transition` and `LedgerSnapshot` are defined in Tasks 3 and 4; define them as dataclasses in `backend/parentsense/types.py` in this task so the store can type them.

- [ ] **Step 1: Write the failing tests**: round-trip an `Assignment` (equal after `get`); `upsert` of a changed title keeps the stored state; `load_fixture` on the demo file returns 2; a fixture with a homework item that has no hand-in methods raises `ValueError` mentioning `item 0`; ledger snapshot round-trip; reopening the store on the same path keeps everything.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): store assignments and load a fixture`

### Task 3: Lifecycle and the clock

**Files:**
- Create: `backend/parentsense/clock.py`, `backend/parentsense/lifecycle.py`
- Test: `tests/test_ps_lifecycle.py`

**Interfaces:**
- Consumes: `parentsense_contracts.assignment` (`can_transition`, `LATE_WINDOW`), Task 2's store.
- Produces:
  - `class ClockStatus(Protocol): def synced(self) -> bool`; `class TimedatectlClock` (runs `timedatectl show -p NTPSynchronized --value`, caches the answer 30 s, `False` on any error); `class FixedClock(synced: bool)`; `def clock_from_env() -> ClockStatus` (`PARENTSENSE_ASSUME_CLOCK_SYNCED=true` → `FixedClock(True)`)
  - `@dataclass(frozen=True) class Transition`: `assignment_id`, `attempt`, `from_state`, `to_state`, `at: datetime`, `reason: str` (e.g. `"student_start"`, `"auto_start"`, `"due_by"`, `"guardian_cancel"`), `summary: WindowSummary | None`
  - `class AssignmentConflict(Exception)`, `class AssignmentNotFound(Exception)`
  - `class AssignmentManager` with `__init__(self, store: AssignmentStore, clock: ClockStatus, *, auto_start: bool = True)` and methods: `list(self) -> list[Assignment]`, `active(self) -> Assignment | None`, `mark_seen(id, now)`, `start(id, now) -> Assignment`, `pause(id, now)`, `resume(id, now)`, `finish(id, now)`, `begin_handin(id, now)`, `cancel_handin(id, now)`, `handin_recorded(id, now)` (→ `SUBMITTED`), `apply_decision(id, decision: Decision, now)` (ACCEPT → `ACCEPTED`; REDO → `SCHEDULED`, `redo_count += 1`, new `due_by`), `cancel(id, now)`, `upsert_from_cloud(a: Assignment)` (keeps local `state`, `redo_count`, `seen_at`, and never changes `start_after` of an `ACTIVE`/`PAUSED` attempt), `tick(now, present: bool) -> list[Transition]`. All mutators return or emit `Transition`s; listeners register with `on_transition(cb: Callable[[Transition], None])`.
- Rules (from §3.2): at most one `ACTIVE`/`PAUSED`; `start` allowed any time before `due_by` (else `AssignmentConflict`); auto-start only when `clock.synced()`, `present`, inside `[start_after, due_by]`, picking the `SCHEDULED` item with the earliest `due_by`; at `due_by` (synced only): study block `ACTIVE`/`PAUSED` → `FINISHED`, homework `ACTIVE`/`PAUSED` → `OVERDUE`, never-started either kind → `OVERDUE`; `finish` only for study blocks; `begin_handin` from `OVERDUE` only when `allow_late` and `now <= due_by + LATE_WINDOW`.

- [ ] **Step 1: Write the failing tests** (use a `FixedClock` and explicit `now` values):
  - `test_start_then_second_start_conflicts`: two scheduled items; `start(a)` ok; `start(b)` raises `AssignmentConflict`.
  - `test_auto_start_needs_sync_and_presence`: unsynced → `tick(now_in_window, present=True)` returns `[]`; synced + not present → `[]`; synced + present → one `auto_start` transition to `ACTIVE` for the earliest `due_by`.
  - `test_clock_sync_arrives_mid_window` (index Review Focus 1): unsynced, student starts manually at 17:05; `tick` at `due_by` while unsynced does **not** finish it; after the clock becomes synced a `tick` past `due_by` moves it to `FINISHED` with reason `due_by`, and the window summary has `clock_unsynced is True`.
  - `test_due_by_rules`: study block → `FINISHED`; homework → `OVERDUE`; never started → `OVERDUE`.
  - `test_late_handin_window`: `allow_late` homework `OVERDUE`; `begin_handin` at `due_by + 23 h` ok; at `+25 h` raises.
  - `test_redo_new_attempt`: `SUBMITTED` + REDO decision → `SCHEDULED`, `redo_count == 1`, `attempt == 2`.
  - `test_cloud_edit_keeps_running_start`: an `ACTIVE` item updated by `upsert_from_cloud` with a new `start_after` keeps the old one and the `ACTIVE` state.
  - `test_finish_only_study_block`: `finish` on homework raises `AssignmentConflict`.
- [ ] **Step 2: Run** `uv run --project backend --locked python -m unittest tests.test_ps_lifecycle -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `clock.py` and `lifecycle.py`; every state change goes through one private `_transition(a, to, now, reason)` that checks `can_transition` and records it in the store.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): run the assignment state machine on the edge`

### Task 4: Evidence ledger, checkpoints and recovery

**Files:**
- Create: `backend/parentsense/inputs.py`, `backend/parentsense/ledger.py`
- Modify: `backend/parentsense/lifecycle.py` (one ledger per active attempt; `tick` feeds it; checkpoint every 10 s and on each transition; `recover(now)`)
- Test: `tests/test_ps_ledger.py`, `tests/test_ps_recovery.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class LedgerInput`: `present: bool`, `posture: str`, `camera_moving: bool`, `camera_dark: bool`, `person_seen: bool`, `chair_occupied: bool | None`, `vision_available: bool`, `on_break: bool`
  - `def ledger_input_from_state(state: RuntimeState, *, camera_dark: bool = False) -> LedgerInput`: `present` = `sensors.occupied == 1` or (`occupied is None` and `person_detected is True`); `camera_moving` from `vision_runtime.cameraMoving` (missing → `False`); `on_break` = session state `BREAK`; `vision_available` from `sensors.vision_available is True`. (`camera_dark` is wired by WP09; until then the runtime passes `False`.)
  - `class EvidenceLedger` with `__init__(self, assignment_id: str, attempt: int, started_at: datetime, *, bracket_max_gap_s: float = 120.0)`, `add_second(self, at: datetime, inp: LedgerInput, state: AssignmentState) -> tuple[LedgerCategory, UnverifiedReason | None]`, `record_verdict(self, v: Verdict) -> None`, `record_lock_violation(self, at: datetime) -> None`, `add_offline(self, start: datetime, seconds: int) -> None`, `totals(self) -> LedgerTotals`, `runs(self) -> list[LedgerRun]` (consecutive equal `(category, reason)` merged), `provisional_seconds(self) -> int`, `snapshot(self) -> LedgerSnapshot`, `@classmethod restore(cls, s: LedgerSnapshot) -> EvidenceLedger`
  - Classification of one second, first match wins: state `PAUSED` → `paused`; not `present` or `on_break` → `break`; covered by a verdict (see Global Constraints) → `ACTIVITY_CATEGORY[label]` (an `UNCLEAR` verdict → `unverified` with its reason); otherwise `unverified` with the reason priority from Global Constraints.
  - `AssignmentManager.record_lock_violation(self, now: datetime, route: str) -> None` (forwards to the active ledger and counts it for the window summary's `lock_violations`; no-op without an active assignment), `AssignmentManager.ledger(self, assignment_id: str) -> EvidenceLedger | None`, `AssignmentManager.record_verdict(self, v: Verdict) -> None` (forwards to the active ledger; used by WP09)
  - `AssignmentManager.recover(self, now: datetime) -> list[Transition]`: for an `ACTIVE`/`PAUSED` assignment with a checkpoint, `add_offline(checkpoint_at, seconds_between)` once, then resume ticking the same attempt.

- [ ] **Step 1: Write the failing tests**:
  - `test_categories`: one second each of paused, absent (`break`), on break (`break`), present with no verdict (`unverified/no_check`), camera moving (`unverified/camera_moving`), chair occupied but nobody seen (`no_person_seen`), posture `UNKNOWN` still camera (`model_unknown`).
  - `test_bracketing_same_label`: verdict `WRITING` at t=0, 60 present seconds, verdict `WRITING` at t=60 → `on_task == 60`, `provisional_seconds == 0`.
  - `test_bracketing_breaks`: second verdict `PHONE_IN_USE` → the 60 s stay `unverified/no_check`; gap 130 s with the same label → stays `no_check`; a `NO_PERSON` second in between → stays `no_check`.
  - `test_screen_never_verified`: two `SCREEN_WORK` verdicts bracket 30 s → `screen == 30`, `on_task == 0`.
  - `test_lock_violation_reason_wins`: a violation recorded at t → that second is `unverified/lock_violation` even while the camera moves.
  - `test_runs_merge`: 10 s on task then 5 s break → two runs with `seconds` 10 and 5.
  - `test_restart_adds_one_offline_run` (index Review Focus 2): active assignment, 25 ticks, checkpoint at t=20 (every 10 s), manager discarded, new manager on the same store; `recover(now = t+120)` adds exactly one `offline` run of 100 s, the attempt is unchanged, and calling `recover` again adds nothing.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** Keep a pending span `(since, label)` after each verdict; resolve it on the next verdict or when it exceeds `bracket_max_gap_s`.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): classify every assignment second in the evidence ledger`

### Task 5: Window summary

**Files:**
- Create: `backend/parentsense/summary.py`
- Modify: `backend/parentsense/lifecycle.py` (closing transitions carry `summary`)
- Test: `tests/test_ps_summary.py`

**Interfaces:**
- Consumes: Task 4's ledger, the existing `backend/session_summary.py` functions.
- Produces: `ConditionsProvider = Callable[[datetime, datetime], ConditionsSummary]`; `def conditions_from_store(store: Store) -> ConditionsProvider` (reads `Store.history(since)` for the window and reuses the session-summary aggregation: time-weighted temperature and humidity, energy-averaged noise dBFS, `GOOD` share of valid posture time, motion episodes, number of `POSTURE_WARNING` events in the window); `def build_window_summary(a: Assignment, ledger: EvidenceLedger, end_state: AssignmentState, ended_at: datetime, conditions: ConditionsSummary, *, clock_unsynced: bool, phone_parked_seconds: int = 0, handin_id: str | None = None) -> WindowSummary`. `AssignmentManager.__init__` gains `conditions: ConditionsProvider`.

- [ ] **Step 1: Write the failing tests**: a closed study block yields a `WindowSummary` whose totals equal the ledger's and whose `attempt` matches; with no samples in the window every `ConditionsSummary` field is `None` (never 0) and `posture_warnings == 0`; with samples at 28 °C and 30 °C for equal durations, `temperature_c_avg == 29.0`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): build the window summary on close`

### Task 6: Window lock and Console PIN

**Files:**
- Create: `backend/parentsense/lock.py`, `backend/parentsense/pin.py`
- Test: `tests/test_ps_lock.py`, `tests/test_ps_pin.py`

**Interfaces:**
- Produces:
  - `COMFORT_FIELDS: frozenset[str]` = the §8.2 Comfort list (`posture_warning_seconds`, `lean_warning_seconds`, `noise_warning_seconds`, `environment_warning_seconds`, `warm_warning_c`, `warning_cooldown_seconds`, `break_interval_minutes`, `eye_break_interval_minutes`, `break_duration_seconds`, `noise_warning_dbfs`, `quiet_dbfs`, `adaptive_reminders`, `buzzer_enabled`), (`self_checks` and `self_buzzer` join this list when self-time checks are built, Later)
  - `class Locked(Exception)` with `route: str`; `class WindowLock` with `__init__(self, manager: AssignmentManager)`, `locked(self) -> bool`, `check(self, route: str, now: datetime) -> None` (raises `Locked` and calls `manager.record_lock_violation(now, route)` when locked), `check_settings_patch(self, changes: Mapping[str, object], now: datetime) -> None` (raises only if a non-comfort key is present)
  - `class PinStore` with `__init__(self, store: AssignmentStore)`, `is_set() -> bool`, `set_pin(pin: str) -> None` (exactly 6 digits; raises `ValueError` otherwise; `AssignmentConflict` if already set), `verify(pin: str, now: datetime) -> bool` (5 failed tries per 10 min → raises `TooManyTries`); hash with `hashlib.scrypt(n=2**14, r=8, p=1)` and a 16-byte random salt, stored in `ps_kv`
  - `class AdminSessions`: `issue(now) -> tuple[str, datetime]` (token `secrets.token_urlsafe(32)`, 10 min), `valid(token: str | None, now) -> bool`; cookie name `ps_admin`, `HttpOnly`, `SameSite=Strict`, path `/api`

- [ ] **Step 1: Write the failing tests**: `test_locked_states` (`ACTIVE`, `PAUSED`, `HANDIN_PENDING` lock; `SCHEDULED`, `SUBMITTED` don't); `test_violation_recorded` (a `check("POST /api/mode")` while active raises `Locked` and the ledger gets a `lock_violation` second); `test_comfort_patch_allowed` (`{"break_interval_minutes": 40}` passes while locked; `{"confidence_min": 0.3}` raises); `test_pin_format`, `test_pin_verify_and_rate_limit` (5 wrong → `TooManyTries`, then after 10 min a right PIN verifies), `test_pin_not_stored_plain` (`"123456"` doesn't appear in `ps_kv`).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(parentsense): add the window lock and the Console PIN`

### Task 7: Implement the API and wire the runtime

**Files:**
- Create: `backend/parentsense/runtime.py`
- Modify: `backend/parentsense/api.py` (real handlers), `backend/main.py` (build `ParentSenseRuntime` when enabled; call `parentsense.tick(now)` in `Runtime.tick()` after `engine.step()`; add `Depends(lock_guard("<route>"))` to `POST /api/mode`, `POST /api/vision/input`, `POST /api/vision/preview`, `POST /api/demo`, `POST /api/demo/vision-source`; `PATCH /api/settings` calls `check_settings_patch` and, outside assignments with a PIN set, requires an admin session for non-comfort keys), `backend/config.py`, `backend/API.md`
- Test: `tests/test_ps_api.py`

**Interfaces:**
- Produces: `class ParentSenseRuntime` with `__init__(self, *, db_path: Path, engine: FocusGuardEngine, store: Store, clock: ClockStatus, dev: bool)`, `tick(self, now: datetime) -> None` (builds `LedgerInput` from `runtime.state()`, ticks the manager), `router() -> APIRouter`, properties `manager`, `lock`, `pins`, `sessions`; on start: `recover(now)` then `load_fixture` if `PARENTSENSE_ASSIGNMENTS_FIXTURE` is set. Starting an assignment in demo mode: when `dev` is false, the engine is switched to hardware mode first (spec §3.3 "forced to hardware"); when `dev` is true, demo mode is allowed.
- Exception mapping: `AssignmentNotFound` → 404, `AssignmentConflict` → 409, `Locked` → 423 `{"detail": "Locked during an assignment"}`, `TooManyTries` → 429.

- [ ] **Step 1: Write the failing tests** (`TestClient`, `PARENTSENSE_ENABLED=true`, `PARENTSENSE_ASSUME_CLOCK_SYNCED=true`, fixture loaded, patched clock as in `tests/test_api.py`):
  - `test_list_and_start`: `GET /api/assignments` returns 2; `POST …/start` → `ACTIVE`; after 5 runtime ticks `GET …/ledger` totals sum to 5 seconds.
  - `test_two_tabs_start` (index Review Focus 5): two `POST …/start` for different items → second is 409; for the same item twice → second is 409 and `transitions()` has one `ACTIVE` entry.
  - `test_lock_blocks_mode_and_preview`: while active, `POST /api/mode` and `POST /api/vision/preview` → 423, and the ledger shows `lock_violation` seconds; after `finish`, `POST /api/mode` works.
  - `test_settings_patch_during_assignment`: comfort key 200, engine key 423.
  - `test_pin_flow`: `GET /api/pairing` → `pin_set false`; `POST /api/admin/pin` 204; second time 409; `POST /api/admin/unlock` wrong → 401, right → 200 with cookie; non-comfort `PATCH /api/settings` without the cookie → 401, with it → 200.
  - `test_disabled_by_default`: without `PARENTSENSE_ENABLED`, `GET /api/assignments` is 404 and the golden test still passes.
- [ ] **Step 2: Run** `uv run --project backend --locked python -m unittest tests.test_ps_api -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite, pyright, OpenAPI diff, and frontend `check:api`. Expected: PASS. Then run the backend on a laptop with the fixture (`PARENTSENSE_ENABLED=true PARENTSENSE_ASSIGNMENTS_FIXTURE=tests/fixtures/assignments_demo.json PARENTSENSE_ASSUME_CLOCK_SYNCED=true`) and start an assignment with `curl`; note the result in the PR.
- [ ] **Step 5: Commit** `feat(parentsense): serve the assignment API and lock the desk during assignments` — milestone **M1** once merged.
