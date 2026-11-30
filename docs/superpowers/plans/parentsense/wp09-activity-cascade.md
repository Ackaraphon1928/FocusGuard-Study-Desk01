# WP09 Activity Checks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** During an assignment the desk checks what the student is doing (tier 1 triggers on the Pi, tier 3 cloud vision on a desk crop), turns verdicts into ledger time, confirms off-task episodes and sounds the enforcement buzzer when the family rule allows it.

**Architecture:** Edge code in `backend/parentsense/activity/`: a `CheckScheduler` decides when a check opens (T1, T4, T5, T6), a `DeskCropper` cuts the desk region from the latest frame in RAM, a `VisionClient` calls the device API's `visionCheck`, and an `ActivityRouter` applies each verdict (engine source, ledger, MQTT, confirmation, enforcement). Cloud code in `cloud/src/parentsense_cloud/vision/`: the vision-check Lambda calls Bedrock with a strict JSON tool schema and keeps a daily per-device budget. **Tier 2 (desk detector) is Later** (spec §13.1); its slot in the cascade is a function that always escalates. The camera's local phone-in-hand signal is only a *hint*: `ActivityService.tick` passes it to `CheckScheduler.tick(..., phone_hint=…)`, which opens a T1 check (cooldown `LOCAL_HINT_COOLDOWN_SECONDS`, unmeasured), and that check goes to tier 3 (spec §5.2, §5.3).

**Tech Stack:** Python, NumPy + OpenCV (already in the vision extra), Pillow-free JPEG via `cv2.imencode`, boto3 `bedrock-runtime` Converse API, moto, pyright strict, unittest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §5.0–§5.7, §6.3, §9.2 (`vision-check`), §8.3 (crops never stored). Flows: Flow 3 (study block with checks), Flow 4 (off-task episode and enforcement), D12–D14 (check indicator), D16 (enforcement alert on the Console). Index: Review Focus.

**Owns:** `backend/parentsense/activity/**`, `backend/models.py` (`ACTIVITY_SOURCE` and the five `SensorSnapshot` fields), `backend/engine.py` (clear on presence/posture change only), `backend/rules.py` (`LEAN_WARNING` suppression and `beep_pattern`), `backend/sinks.py` (patterns), `backend/parentsense/inputs.py` (`camera_dark`), `backend/parentsense/api.py` (`POST /api/checks/now`), `frontend/openapi.json` + `frontend/src/client/**` (regenerated), the Console check indicator and enforcement overlay (`frontend/src/components/assignments/{CheckIndicator,EnforcementAlert}.tsx`), `cloud/src/parentsense_cloud/vision/**`, `tests/test_ps_checks.py`, `tests/test_ps_crop.py`, `tests/test_ps_activity.py`, `tests/test_beep_patterns.py`, `cloud/tests/test_vision.py`, `tests/fixtures/engine_golden*` (regenerated once, see Task 2).

**Depends on:** WP03 (ledger, `record_verdict`), WP07 (device client, outbox, publishers), WP02b (`PosturePrediction`), WP06 Task 1 (`visionCheck` contract). Deploy and the live check need WP05 applied and Bedrock model access.

**Checks:** backend suite, pyright 0 errors, cloud suite and pyright, frontend checks; on the Pi (human): one study block with real checks, results in the PR (counts only, never images).

## Global Constraints

The index's Global Constraints apply. In this WP also:

- A desk crop is never written to disk, logged, or put in an exception message. It lives in a local variable for one check and is dropped. The Lambda processes it in memory and stores nothing but `{thing_id, trigger, tier, latency_ms, model, outcome}`.
- Crop region: from just below the shoulder line to the bottom of the frame, both hands plus a 10 % margin; from keypoints when available, else the lower 60 % of `person_box`, else the fixed calibrated region (the whole lower half of the home view until camera zones exist). Long side ≤ 640 px, JPEG quality 75, target ≤ 40 KB (re-encode at quality 60 once if larger). Never the full frame.
- Gates for any check: fused `present`, pan tracker `SETTLED`/`CENTERED` or tracking off, assignment `ACTIVE` (not `PAUSED`).
- With `ai_images` off there is no tier 2 in the MVP, so **no checks open**; the ledger keeps `unverified/no_check` for present time and the Console says "AI checks are off for this desk".
- Initial values (each a named constant in `backend/parentsense/activity/constants.py`): T1 lean ≥ 8 s, cooldown 30 s; T6 confirmation 20–30 s after a first `PHONE_IN_USE`/`HEAD_DOWN`; verdict freshness 120 s; enforcement pair gap 20–120 s; tier-3 confidence threshold 0.8; enforcement cooldown 300 s; daily cloud budget **150 checks per device** (cloud side, `VISION_DAILY_BUDGET`); T5 student "Check now" at most once per 60 s.
- Self-time checks (`self_checks`) and `self_buzzer` are Later (spec §13.1): checks open only in assignments.

## Review Focus

- **A slow tier-3 reply arrives after a newer verdict** (network lag): the older verdict is dropped quietly and the ledger and the engine keep the newer one. Pinned in Task 4.
- **The student leaves mid-check**: presence goes false between the crop and the reply; the verdict still lands in the timeline but doesn't cover time after the presence change, and the engine source is cleared. Pinned in Task 4.
- **Bedrock returns prose or a label outside the enum**: the Lambda answers `UNCLEAR`, never 500, and the edge records `unverified/unclear`. Pinned in Task 5.
- **The buzzer fires on one bad frame**: a single `PHONE_IN_USE` never alerts; two in a row 15 s apart don't either (gap < 20 s). Pinned in Task 6.
- **The Pi loses Wi-Fi during a check**: the call fails within 8 s, the verdict is `UNCLEAR/ai_unavailable`, and the scheduler keeps going. Pinned in Task 3.

---

### Task 1: Freeze the check API and the engine fields

**Files:**
- Modify: `backend/models.py` (`ACTIVITY_SOURCE = "activity"` in `SOURCES`, `SensorSnapshot` gains `activity: str | None`, `activity_confidence: float | None`, `activity_tier: int | None`, `activity_check_id: str | None`, `phone_parked: bool | None`), `backend/parentsense/views.py` (`CheckStatus`), `backend/parentsense/api.py` (`POST /api/checks/now` → `checkNow`, 202 `CheckStatus`, 409 when one is open, 429 within 60 s; `GET /api/checks/current` → `getCurrentCheck`), `frontend/openapi.json`, `frontend/src/client/**`
- Test: `tests/test_ps_api_contract.py` (extend)

**Interfaces:**
- Produces: `CheckStatus`: `check_id: str | None`, `state: Literal["idle", "checking", "sent_to_cloud"]`, `trigger: CheckTrigger | None`, `opened_at: AwareDatetime | None`, `by_guardian: bool` (Peek), `last: Verdict | None`, `ai_images: bool`, `budget_left_today: int | None`. Handlers return 501 until Task 4.

- [ ] **Step 1: Write the failing test**: the exported document has `checkNow` and `getCurrentCheck` with `CheckStatus`; `SOURCES[ACTIVITY_SOURCE]` exists and `SensorSnapshot` has the five fields.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement**; regenerate the Console client.
- [ ] **Step 4: Run** the backend suite and `npm --prefix frontend run typecheck`. Expected: PASS, golden test still PASS (no activity data, fields absent from the golden payload; if the snapshot serialiser now emits the five keys as `null`, regenerate once with `python -m tests.engine_golden --write` and say in the PR that the diff is only those keys).
- [ ] **Step 5: Commit** `feat(activity): freeze the check API and the activity source`

### Task 2: Activity source behaviour in the engine and rules

**Files:**
- Modify: `backend/engine.py`, `backend/rules.py`
- Test: `tests/test_ps_activity.py` (engine part)

**Interfaces:**
- Produces: the engine calls `clear_internal(ACTIVITY_SOURCE)` when fused presence changes or the posture becomes `NO_PERSON`/`UNKNOWN`, not on other posture changes; `ingest_internal(ACTIVITY_SOURCE, …, captured=…)` with a `captured` older than the current activity's is ignored and returns an `IngestAck` with `accepted=False` (no exception). `RuleContext` gains `activity_fresh_on_paper: bool` (`activity in {WRITING, READING}` and still valid); `LEAN_WARNING` doesn't fire while it's true.

- [ ] **Step 1: Write the failing tests**: ingest `WRITING`, posture `GOOD → LEAN_FORWARD` keeps it; posture `→ NO_PERSON` clears it; presence false clears it; an older `captured` is ignored; `LEAN_FORWARD` for 60 s with fresh `WRITING` produces no `LEAN_WARNING`, without it produces one.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite (golden unchanged apart from Task 1's keys) and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(activity): keep activity verdicts in the engine and quiet the lean hint`

### Task 3: Scheduler, desk crop and the vision client

**Files:**
- Create: `backend/parentsense/activity/{__init__,constants,scheduler,crop,client}.py`
- Test: `tests/test_ps_checks.py`, `tests/test_ps_crop.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class CheckRequest(check_id: str, trigger: CheckTrigger, due_at: datetime, cmd_id: str | None = None)`
  - `class CheckScheduler` with `__init__(self, *, rules: Callable[[], FamilyRules | None], rng: random.Random)`, `tick(self, now: datetime, gate_open: bool, posture: str, assignment_active: bool, phone_hint: bool = False) -> CheckRequest | None` (`phone_hint` opens at most one T1 check per `LOCAL_HINT_COOLDOWN_SECONDS`, after a pending T6), `request_now(self, now: datetime, *, cmd_id: str | None = None) -> CheckRequest` (T5; raises `CheckBusy` when one is open, `CheckRateLimited` for the student 60 s limit), `schedule_confirmation(self, at: datetime) -> None` (T6 at `at + uniform(20, 30)` s), `closed(self, check_id: str) -> None`. T4 draws the next gap from `rng.expovariate(1 / SPOT_CHECK_MEAN_SECONDS[spot_checks])` after every T4, no minimum gap; `off` disables T4. At most one check open.
  - `def desk_crop(frame: BGRImage, prediction: PosturePrediction | None) -> bytes | None` (JPEG bytes per Global Constraints; `None` when no person is seen).
  - `class VisionClient` with `__init__(self, api: AuthenticatedClient, thing_id: str, *, timeout_s: float = 8.0)` and `check(self, crop: bytes, req: CheckRequest, context: VisionContext, assignment_id: str) -> Verdict`: 200 → tier-3 verdict; 429 → `UNCLEAR/budget_exhausted`; 403 → `UNCLEAR/ai_unavailable`; timeout or connection error → `UNCLEAR/ai_unavailable`; below 0.8 confidence → `UNCLEAR/unclear`. `VisionContext` is the §9.2 `context` object.

- [ ] **Step 1: Write the failing tests**:
  - `test_spot_checks_rate`: seeded `rng`, `normal`, 3600 ticks of 1 s, gate open → between 30 and 50 T4 requests; `frequent` → between 65 and 95; `off` → 0.
  - `test_t1_lean`: `LEAN_FORWARD` for 8 s opens T1; another 8 s within the 30 s cooldown doesn't.
  - `test_gates`: gate closed or assignment not active → nothing opens.
  - `test_t5_limits`: `request_now` twice within 60 s → `CheckRateLimited`; while a check is open → `CheckBusy`; a guardian request (`cmd_id` set) skips the student limit.
  - `test_crop_below_shoulders` (synthetic 1280×720 frame, keypoints shoulders at y=0.35): the crop's top edge maps to y ≥ 0.35×720, long side ≤ 640, bytes ≤ 40 000; no person → `None`.
  - `test_client_maps_errors` (httpx `MockTransport`): 429 → `budget_exhausted`; timeout → `ai_unavailable` within the 8 s timeout (Review Focus); 200 with confidence 0.6 → `UNCLEAR/unclear`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(activity): schedule checks, crop the desk and call the vision API`

### Task 4: Activity router and wiring

**Files:**
- Create: `backend/parentsense/activity/router.py`, `backend/parentsense/activity/service.py`
- Modify: `backend/parentsense/runtime.py` (build the service when `PARENTSENSE_CLOUD_ENABLED` and a camera exists; worker thread for checks), `backend/parentsense/api.py` (real `checkNow`, `getCurrentCheck`), `backend/parentsense/inputs.py` (`camera_dark` = mean luma of the latest frame < 20 while the chair is occupied; the vision service exposes `latest_luma`)
- Test: `tests/test_ps_activity.py` (router part)

**Interfaces:**
- Produces: `class ActivityRouter` with `__init__(self, *, engine: FocusGuardEngine, manager: AssignmentManager, publishers: Publishers, scheduler: CheckScheduler, enforcement: EnforcementPolicy)` and `on_verdict(self, v: Verdict, now: datetime) -> None`: drop when older than the latest applied (`captured_at`); `engine.ingest_internal(ACTIVITY_SOURCE, …, captured=v.captured_at, valid_until=v.captured_at + 120 s)`; `manager.record_verdict(v)`; `publishers.on_verdict(v, ctx)`; `PHONE_IN_USE`/`HEAD_DOWN` from a non-T6 check → `scheduler.schedule_confirmation(now)`; pass to `enforcement.observe(v, now)`. `class ActivityService` runs one check at a time on a worker thread: take the latest frame and prediction, crop, call `VisionClient`, call `on_verdict`, `scheduler.closed`.

- [ ] **Step 1: Write the failing tests**:
  - `test_older_verdict_dropped` (Review Focus): apply verdict B (captured 17:10:30), then A (captured 17:10:00) → the engine's `activity_check_id` is B's, the ledger has one verdict.
  - `test_presence_change_mid_check` (Review Focus): crop at t, presence false at t+2, verdict at t+5 → timeline has it, ledger time after t+2 is `break`, engine activity cleared.
  - `test_off_task_schedules_confirmation`: first `PHONE_IN_USE` from T4 → a T6 request 20–30 s later; a `PHONE_IN_USE` from T6 schedules nothing.
  - `test_check_now_api`: `POST /api/checks/now` → 202 `checking`; again → 409; after close, within 60 s → 429.
  - `test_camera_dark`: occupied and luma 10 → ledger reason `camera_dark`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(activity): apply verdicts to the ledger, the engine and the cloud`

### Task 5: Vision-check Lambda

**Files:**
- Create: `cloud/src/parentsense_cloud/vision/{__init__,handler,bedrock,prompt,budget}.py`
- Modify: `cloud/src/parentsense_cloud/device/app.py` only if the route needs the shared auth helper
- Test: `cloud/tests/test_vision.py`

**Interfaces:**
- Produces: `handler(event, context)` behind API Gateway IAM auth (the device role only allows `execute-api:Invoke` on its own `/v1/devices/<ThingName>/*` path, WP05 Task 2, so a request for another `thingId` never reaches the Lambda); family rules from the `devices` row: `ai_images` off → 403; budget: atomic `UpdateItem` on the `devices` row (`vision_day = :today`, `vision_count < :budget`) → 429 when exhausted; Bedrock `converse` with the image and a tool `report_activity` whose input schema is the §9.2 200 body (`activity` enum of the seven labels, `confidence` 0–1, `material` ≤ 60, `evidence` ≤ 200), `toolChoice` forcing that tool, `temperature 0`; any parse or validation failure, or a Bedrock error → 200 `{activity: "UNCLEAR", confidence: 0}`; logs only the metadata line. `prompt.py` holds the system prompt: classify only what is visible in a below-the-shoulders desk image, never identify the person, answer `UNCLEAR` when unsure.

- [ ] **Step 1: Write the failing tests** (Bedrock client stubbed with `botocore.stub.Stubber`, DynamoDB with moto):
  - `test_valid_tool_use` → 200 `WRITING`, 0.86.
  - `test_prose_answer_is_unclear` (Review Focus): the model returns text without tool use → `UNCLEAR`.
  - `test_label_outside_enum_is_unclear`: tool input `{"activity": "SLEEPING"}` → `UNCLEAR`.
  - `test_budget`: with `VISION_DAILY_BUDGET=2`, the third call the same day → 429; next day → 200.
  - `test_ai_images_off` → 403; `test_unknown_thing` (no `devices` row) → 403.
  - `test_no_image_in_logs`: captured log records don't contain the base64 prefix `/9j/`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the cloud suite and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): check desk activity with Bedrock within a daily budget`

### Task 6: Enforcement alert and beep patterns

**Files:**
- Create: `backend/parentsense/activity/enforcement.py`
- Modify: `backend/rules.py` (`EventType.ENFORCEMENT_ALERT`), `backend/models.py` (`EventRecord.beep_pattern: NotRequired[Literal["warning", "gentle", "nudge", "enforcement"]]`), `backend/sinks.py` (map patterns; `enforcement` ignores `buzzer_enabled`, the others respect it; `gentle` replaces `warning` when the family `age_profile` is `elementary`)
- Test: `tests/test_ps_activity.py` (enforcement part), `tests/test_beep_patterns.py`

**Interfaces:**
- Produces: `class EnforcementPolicy` with `__init__(self, *, rules: Callable[[], FamilyRules | None], emit: Callable[[EventRecord], None])`, `observe(self, v: Verdict, now: datetime) -> bool` (true when an alert was emitted). Alert when: assignment `ACTIVE`, `enforcement_buzzer` on, two consecutive verdicts with the same label in `{PHONE_IN_USE, HEAD_DOWN}`, 20–120 s apart, no different label between, each tier 3 with confidence ≥ 0.8, cooldown 300 s passed. The event: severity `warning`, message "Phone away, back to the worksheet." (`PHONE_IN_USE`) or "Head up, back to work." (`HEAD_DOWN`), `beep: True`, `beep_pattern: "enforcement"`. Patterns: `warning` 2 × 0.12 s / 0.08 s; `gentle` 1 × 0.3 s; `nudge` 1 × 0.08 s; `enforcement` 3 × 0.15 s / 0.1 s.
- Console: `CheckIndicator` (checking, sent to cloud AI, guardian Peek) and `EnforcementAlert` overlay (D16), driven by `getCurrentCheck` and the events feed.

- [ ] **Step 1: Write the failing tests**:
  - `test_single_verdict_no_alert` and `test_pair_too_close` (Review Focus): one `PHONE_IN_USE` → no alert; two 15 s apart → no alert; two 25 s apart → alert.
  - `test_different_label_between`: `PHONE_IN_USE`, `WRITING`, `PHONE_IN_USE` → no alert.
  - `test_cooldown`: a second qualifying pair 200 s after an alert → no alert; at 310 s → alert.
  - `test_rule_off`: `enforcement_buzzer` false → no alert.
  - `test_patterns` (fake buzzer): `enforcement` plays 3 beeps of 0.15 s even with `buzzer_enabled` false; `warning` with `buzzer_enabled` false plays nothing; elementary profile turns `warning` into one 0.3 s beep.
  - Console: `CheckIndicator` shows "Checking…" for `checking` and "Sent to cloud AI" for `sent_to_cloud`; `EnforcementAlert` shows the event message.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite, pyright and frontend checks. Then on the Pi (human, WP05 applied, Bedrock access on): run one 15-minute study block with `spot_checks: frequent`, hold a phone for a minute, and record in the PR the number of checks, verdict labels, whether the buzzer sounded, and the Bedrock latency range from the Lambda metadata log. These are single-session observations, not measured accuracy.
- [ ] **Step 5: Commit** `feat(activity): confirm off-task episodes and sound the enforcement buzzer`
