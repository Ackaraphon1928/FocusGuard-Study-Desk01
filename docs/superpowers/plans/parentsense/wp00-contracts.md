# WP00 Contracts Package Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One Python package, `parentsense-contracts`, that holds every shape shared by the edge, the cloud and (through OpenAPI) the frontends.

**Architecture:** Pure pydantic v2 models and `StrEnum`s with no I/O. Frozen, strict models with `extra="forbid"`. The edge (`backend/`) and the cloud (`cloud/`) depend on it as a uv path dependency. A script exports JSON Schema for reference.

**Tech Stack:** Python ≥ 3.11, pydantic ≥ 2.9, uv, pyright strict, unittest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §3.2, §5.5, §6.1, §6.3, §6.4, §6.7, §7.3, §8.2, §9.1, §9.3, §7.4. Index: `docs/superpowers/plans/2026-11-30-parentsense-plan.md` (Global Constraints, Frozen interfaces).

**Owns:** `contracts/**`, `backend/pyproject.toml` and `backend/uv.lock` (dependency line only).

**Checks:** `uv run --project contracts --locked python -m unittest discover -s contracts/tests -v` and `uv run --project contracts --locked pyright -p contracts` (0 errors).

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Every model: `model_config = ConfigDict(frozen=True, strict=True, extra="forbid")`. Datetimes must be timezone-aware (`AwareDatetime`).
- Enum values are the exact strings from the spec (upper case for states and labels, lower case for categories and reasons).
- No imports from `backend` or `cloud`.

## Review Focus

- A Shadow document from an older edge version with an extra field must still parse on the cloud: `Reported` models use `extra="ignore"` (the only exception to `forbid`), tested in Task 4.

---

### Task 1: Package skeleton and the assignment schema

**Files:**
- Create: `contracts/pyproject.toml` (name `parentsense-contracts`, version `0.1.0`, `requires-python = ">=3.11"`, dependency `pydantic>=2.9,<3`, dev group `pyright==1.1.414`), `contracts/src/parentsense_contracts/__init__.py`, `contracts/src/parentsense_contracts/assignment.py`, `contracts/pyrightconfig.json` (strict)
- Test: `contracts/tests/test_assignment.py`

**Interfaces:**
- Produces:
  - `class AssignmentState(StrEnum)`: `SCHEDULED, ACTIVE, PAUSED, HANDIN_PENDING, SUBMITTED, ACCEPTED, FINISHED, OVERDUE, CANCELLED`
  - `class AssignmentKind(StrEnum)`: `study_block, homework`; `class WorkType(StrEnum)`: `paper, screen, mixed`; `class HandinMethod(StrEnum)`: `photo, file, mark_done`
  - `class Assignment(BaseModel)`: `assignment_id: str`, `household_id: str`, `thing_id: str`, `student_id: str`, `created_by: str`, `kind`, `title: str (1–80 chars)`, `subject: str (1–40)`, `work_type`, `start_after: AwareDatetime`, `due_by: AwareDatetime`, `expected_minutes: int (5–240)`, `handin_methods: tuple[HandinMethod, ...]`, `handin_default: HandinMethod | None`, `allow_late: bool`, `repeat: None` (MVP: always `None`), `state: AssignmentState = SCHEDULED`, `redo_count: int = 0`, `seen_at: AwareDatetime | None = None`. Property `attempt -> int` = `redo_count + 1`.
  - `TRANSITIONS: Mapping[AssignmentState, frozenset[AssignmentState]]` (every edge of the §3.2 diagram), `TERMINAL_STATES = frozenset({ACCEPTED, FINISHED, CANCELLED})`, `def can_transition(a: AssignmentState, b: AssignmentState) -> bool`, `LATE_WINDOW = timedelta(hours=24)`

- [ ] **Step 1: Write the failing tests** in `contracts/tests/test_assignment.py`:
  - `test_every_spec_edge_is_allowed`: for each pair in the §3.2 diagram (19 edges, e.g. `(SCHEDULED, ACTIVE)`, `(HANDIN_PENDING, ACTIVE)`, `(SUBMITTED, SCHEDULED)`, `(OVERDUE, HANDIN_PENDING)`, `(OVERDUE, CANCELLED)`), `assert can_transition(a, b)`.
  - `test_terminal_states_have_no_exits`: `for s in TERMINAL_STATES: assert TRANSITIONS[s] == frozenset()`.
  - `test_finished_cannot_restart`: `assert not can_transition(FINISHED, ACTIVE)`.
  - `test_study_block_has_no_handin`: building an `Assignment` with `kind=study_block, handin_methods=(photo,)` raises `ValidationError`.
  - `test_homework_default_must_be_allowed`: `kind=homework, handin_methods=(mark_done,), handin_default=photo` raises.
  - `test_due_after_start`: `due_by <= start_after` raises; naive datetimes raise.
  - `test_spec_example_parses`: the §6.1 JSON (with `"repeat": null`) parses and `attempt == 1`.
- [ ] **Step 2: Run** `uv run --project contracts python -m unittest contracts.tests.test_assignment -v` (create the uv project first). Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** `assignment.py` with the names above; validation in one `@model_validator(mode="after")`.
- [ ] **Step 4: Run** the tests and pyright. Expected: PASS, 0 errors.
- [ ] **Step 5: Commit** `feat(contracts): add the assignment schema and state transitions`

### Task 2: Ledger, activity, hand-in and evidence models

**Files:**
- Create: `contracts/src/parentsense_contracts/{ledger,activity,handin,evidence}.py`
- Test: `contracts/tests/test_ledger_activity.py`

**Interfaces:**
- Produces:
  - `LedgerCategory(StrEnum)`: `on_task, screen, off_task, break, unverified, paused, offline` (member name `break_` for `break`)
  - `UnverifiedReason(StrEnum)`: `no_check, unclear, budget_exhausted, ai_unavailable, camera_dark, no_person_seen, camera_moving, chair_unavailable, model_unknown, sensors_stale, lock_violation`
  - `LedgerRun`: `category`, `reason: UnverifiedReason | None`, `start: AwareDatetime`, `seconds: int ≥ 1`; validator: `reason` set if and only if `category == unverified`
  - `LedgerTotals`: `seconds: dict[LedgerCategory, int]` (all seven keys present, ≥ 0), `unverified_by_reason: dict[UnverifiedReason, int]`; property `present_seconds` = on_task + screen + off_task + unverified
  - `ConditionsSummary`: `temperature_c_avg`, `humidity_percent_avg`, `noise_dbfs_avg`, `posture_good_ratio` (0–1), all `float | None`; `motion_episodes: int | None`; `posture_warnings: int`
  - `WindowSummary`: `assignment_id`, `attempt: int ≥ 1`, `started_at`, `ended_at`, `end_state: AssignmentState`, `totals: LedgerTotals`, `phone_parked_seconds: int`, `conditions: ConditionsSummary`, `handin_id: str | None`, `clock_unsynced: bool`, `lock_violations: int`
  - `ActivityLabel(StrEnum)`: `WRITING, READING, SCREEN_WORK, PHONE_IN_USE, HEAD_DOWN, OTHER, UNCLEAR`; `CheckTrigger(StrEnum)`: `T1, T2, T3, T4, T5, T6`
  - `ACTIVITY_CATEGORY: Mapping[ActivityLabel, LedgerCategory]` per §5.5 (`UNCLEAR → unverified`)
  - `Verdict`: `check_id`, `label`, `confidence: float (0–1)`, `tier: Literal[1, 2, 3]`, `trigger: CheckTrigger`, `captured_at: AwareDatetime`, `phone_parked: bool = False`, `cmd_id: str | None = None`, `reason: UnverifiedReason | None = None` (required when `label == UNCLEAR`, else `None`), `material: str | None = None`, `evidence: str | None (≤ 200 chars)`
  - `Completion(StrEnum)`: `EMPTY, PARTIAL, MOSTLY, COMPLETE, UNCLEAR, SELF_REPORTED`; `HandinVerdict`: fields of the §6.4 JSON (`handin_id, method, matches_subject: Literal["YES","NO","UNCLEAR"] | None, material, completion, confidence, evidence, reuse_suspected, late`)
  - `EvidenceKind(StrEnum)`: `off_task, posture`; `EvidencePhoto`: `evidence_id, assignment_id, attempt, kind, label: str, at: AwareDatetime, disputed: bool = False, dispute_note: str | None (≤ 140)`

- [ ] **Step 1: Write the failing tests**:
  - `test_activity_categories_match_spec`: `ACTIVITY_CATEGORY[WRITING] is on_task`, `[SCREEN_WORK] is screen`, `[OTHER] is off_task`, `[UNCLEAR] is unverified`, and every `ActivityLabel` has an entry.
  - `test_unclear_verdict_needs_reason`: `Verdict(label=UNCLEAR, reason=None, …)` raises; `Verdict(label=WRITING, reason=no_check, …)` raises.
  - `test_run_reason_only_for_unverified`: `LedgerRun(category=on_task, reason=unclear, …)` raises; `LedgerRun(category=unverified, reason=None, …)` raises.
  - `test_totals_require_all_categories`: missing `offline` key raises; `present_seconds` of `{on_task: 60, screen: 10, off_task: 5, unverified: 20, break: 30, paused: 0, offline: 0}` is `95`.
  - `test_handin_example_parses`: the §6.4 verdict JSON parses.
- [ ] **Step 2: Run** `uv run --project contracts python -m unittest contracts.tests.test_ledger_activity -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the four modules.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS, 0 errors.
- [ ] **Step 5: Commit** `feat(contracts): add ledger, activity, hand-in and evidence models`

### Task 3: Family rules and persona presets

**Files:**
- Create: `contracts/src/parentsense_contracts/family.py`
- Test: `contracts/tests/test_family.py`

**Interfaces:**
- Produces:
  - `SpotChecks(StrEnum)`: `off, normal, frequent`; `SPOT_CHECK_MEAN_SECONDS = {normal: 90.0, frequent: 45.0}`
  - `ReportPersona(StrEnum)`: `supportive, asian_parent`; `AgeProfile(StrEnum)`: `elementary, lower_secondary, solo`
  - `EvidencePhotoRules`: `off_task: bool = False`, `posture: bool = False`
  - `FamilyRules`: `enforcement_buzzer: bool`, `spot_checks: SpotChecks = normal`, `ai_images: bool = True`, `evidence_photos: EvidencePhotoRules`, `age_profile: AgeProfile`, `report_persona: ReportPersona = supportive`, `cousin_name: str = "your cousin"` (1–30 chars)
  - `def default_rules(age_profile: AgeProfile) -> FamilyRules` (Supportive preset for that age)
  - `def apply_persona(rules: FamilyRules, persona: ReportPersona) -> FamilyRules`: returns a copy with the preset fields of the §7.3 table set and `report_persona = persona`; keeps `age_profile` and `cousin_name`
  - `def is_custom(rules: FamilyRules) -> bool`: true when any preset field differs from `apply_persona(rules, rules.report_persona)`

- [ ] **Step 1: Write the failing tests**:
  - `test_asian_parent_preset`: `r = apply_persona(default_rules(elementary), asian_parent)`; assert `r.spot_checks is frequent`, `r.enforcement_buzzer`, `r.ai_images`, `r.evidence_photos == EvidencePhotoRules(off_task=True, posture=True)`, `r.age_profile is elementary`.
  - `test_supportive_buzzer_by_age`: `default_rules(elementary).enforcement_buzzer is False`; `default_rules(lower_secondary).enforcement_buzzer is True`; both have photos off and `spot_checks is normal`.
  - `test_custom_detected`: `r = apply_persona(default_rules(lower_secondary), asian_parent)`; `assert not is_custom(r)`; `assert is_custom(r.model_copy(update={"spot_checks": SpotChecks.normal}))`.
  - `test_cousin_name_kept_and_bounded`: a custom `cousin_name="Cousin Bank"` survives `apply_persona`; a 31-char name raises.
  - `test_spot_check_means`: `SPOT_CHECK_MEAN_SECONDS[frequent] == 45.0` and `off` has no entry.
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement** `family.py`. The preset table lives in one private dict keyed by `(persona, age_profile)` for `enforcement_buzzer` and by `persona` for the rest.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(contracts): add family rules and persona presets`

### Task 4: MQTT envelope, Shadows and commands

**Files:**
- Create: `contracts/src/parentsense_contracts/{mqtt,shadow,cmd}.py`, `contracts/tests/fixtures/settings_shadow.json`, `contracts/tests/fixtures/assignments_shadow.json` (the two §9.3 examples with `"..."` replaced by real ISO times)
- Test: `contracts/tests/test_wire.py`

**Interfaces:**
- Produces:
  - `Source = Literal["hardware", "simulator"]`; `Envelope`: `schema_version: Literal[1] = 1`, `event_id: str` (UUID4 string), `thing_id`, `ts: AwareDatetime`, `source`, `clock_synced: bool`, `assignment_id: str | None = None`, `attempt: int | None = None`
  - `DeviceTopic = Literal["chair", "environment", "posture", "activity", "assignment", "session", "health", "cmd", "cmd/ack", "handin/result"]`; `def device_topic(thing_id: str, name: DeviceTopic) -> str` → `parentsense/v1/{thing_id}/{name}`; `def live_topic(household_id: str, thing_id: str, name: str) -> str`
  - Payload models, each subclassing `Envelope`: `ChairMessage(occupied: Literal[0,1] | None, episode_duration_ms: int | None, gyro_rms_deg_s: float | None, accel_dyn_g: float | None, imu_ok: bool | None)`, `EnvironmentMessage(temperature_c, humidity_percent, noise_dbfs: float | None)`, `PostureMessage(label: PostureLabel, confidence: float | None, model: str, tracker_state: str | None, fps: float | None)`, `ActivityMessage(verdict: Verdict)`, `AssignmentMessage(state: AssignmentState, at: AwareDatetime, totals: LedgerTotals | None, summary: WindowSummary | None, handin_id: str | None)`, `SessionMessage(summary: dict[str, object])`, `HealthMessage(online: bool, versions: dict[str, str], pi_temperature_c: float | None, outbox_depth: int, clock_synced: bool, locked: bool, chair_link: str)`. `HandinResultMessage(verdict: HandinVerdict)` (published by the cloud on `handin/result`; `assignment_id` and `attempt` are set). `PostureLabel` is a `Literal` of the six labels, defined in `mqtt.py`.
  - `PairingReport(code_hash: str, expires_at: AwareDatetime)`; `SettingsDesired(config_version: int, household_id: str | None, student_id: str | None, family: FamilyRules | None, comfort_proposal: dict[str, object] | None)`; `SettingsReported(config_version: int, family: FamilyRules | None, self_sharing: dict[str, bool], sharing_paused: bool, pairing: PairingReport | None, paired: bool)`
  - `AssignmentItem` (the compact §9.3 item: `id, kind, title, subject, work_type, start_after, due_by, expected_minutes, handin_methods, handin_default, allow_late`); `Decision(action: Literal["ACCEPT", "REDO"], due_by: AwareDatetime | None, note: str | None ≤ 140)` (validator: `REDO` needs `due_by`); `AssignmentsDesired(version: int, items: tuple[AssignmentItem, ...], decisions: dict[str, Decision], cancelled: tuple[str, ...])`; `AssignmentsReported(version: int, states: dict[str, AssignmentState], seen: dict[str, AwareDatetime])`
  - `def assignments_shadow_fits(doc: AssignmentsDesired) -> bool`: `len(items) <= 20` and the JSON encoding is ≤ 7 000 bytes (margin under the 8 KB Shadow limit)
  - `CommandKind(StrEnum)`: `nudge, capture_now, calibrate_posture`; `Command(cmd_id, kind, issued_at, expires_at: AwareDatetime, message: str | None ≤ 80)` (validator: `nudge` needs `message`); `AckStatus(StrEnum)`: `done, expired, not_in_assignment, rate_limited, rejected`; `CommandAck(cmd_id, status, at, check_id: str | None)`
  - `*Reported` models use `extra="ignore"`; all others `forbid`.

- [ ] **Step 1: Write the failing tests**:
  - `test_topics`: `device_topic("desk001", "cmd/ack") == "parentsense/v1/desk001/cmd/ack"`; `live_topic("h-17", "desk001", "posture") == "parentsense/v1/live/h-17/desk001/posture"`.
  - `test_spec_shadows_parse`: both fixture files parse into `SettingsDesired`/`SettingsReported` and `AssignmentsDesired`/`AssignmentsReported`; `family.spot_checks is SpotChecks.frequent`; the REDO decision has `note == "Show the working for Q5"`.
  - `test_reported_ignores_unknown_fields`: `SettingsReported` with an extra `"future_field": 1` parses; `SettingsDesired` with it raises.
  - `test_shadow_budget`: 20 items with 80-char titles fit; 21 items don't.
  - `test_nudge_needs_message` and `test_redo_needs_due_by`.
  - `test_envelope_event_id_is_uuid`: a non-UUID string raises.
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement** the three modules.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(contracts): add MQTT, Shadow and command payloads`

### Task 5: JSON Schema export and backend dependency

**Files:**
- Create: `contracts/src/parentsense_contracts/export.py`, `contracts/schema/*.json` (generated), `contracts/README.md` (what the package is, how to add a field, how to regenerate)
- Modify: `backend/pyproject.toml` (add `parentsense-contracts` with `[tool.uv.sources] parentsense-contracts = { path = "../contracts", editable = true }`), `backend/uv.lock`
- Test: `contracts/tests/test_export.py`

**Interfaces:**
- Produces: `python -m parentsense_contracts.export <out_dir>` writes one `<Model>.schema.json` per top-level model (`Assignment`, `WindowSummary`, `Verdict`, `FamilyRules`, `SettingsDesired`, `SettingsReported`, `AssignmentsDesired`, `AssignmentsReported`, `Command`, `CommandAck`, `HandinVerdict`, `EvidencePhoto`, and every `*Message`), sorted keys, 2-space indent, trailing newline.

- [ ] **Step 1: Write the failing test** `test_committed_schema_is_fresh`: export to a temp dir and compare byte-for-byte with `contracts/schema/`.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement** `export.py`, run it to write `contracts/schema/`, add the backend dependency, run `uv lock --project backend`.
- [ ] **Step 4: Run** the contracts tests, then `uv run --project backend --locked python -c "import parentsense_contracts"` and the full backend suite. Expected: PASS, backend tests unchanged.
- [ ] **Step 5: Commit** `feat(contracts): export JSON Schema and depend on contracts from the backend`
