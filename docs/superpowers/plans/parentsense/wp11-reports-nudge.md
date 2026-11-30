# WP11 Reports, Nudge and Peek Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every closed assignment gets a report with deterministic numbers and a persona narrative (Supportive or Asian Parent Mode, with the fictional cousin line in Asian Parent Mode); the guardian can Nudge and Peek during a running assignment.

**Architecture:** Cloud: `report/` computes `ReportNumbers` from the stored windows and hand-in, asks a Bedrock text model for a narrative that may only use named placeholders (no digits), fills them from the numbers, and falls back to a fixed template per persona. Ingest invokes the report Lambda asynchronously when a window summary, a hand-in result or a decision arrives. `portal/routes_cmd.py` sends `cmd` messages with rate limits and a 30 s TTL. Edge: command handlers for `nudge` (Console message + `nudge` chirp) and `capture_now` (a T5 check via WP09's scheduler).

**Tech Stack:** Python, boto3 (Bedrock Converse, Lambda invoke, iot-data), moto, React (Portal and Console), pyright strict, unittest, vitest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §6.5, §7.3 (personas, wording rules, cousin, nudge presets), §7.4 (Nudge, Peek, ack statuses). Flows: Flow 4 (live, Peek and Nudge), Flow 5 (report), D26–D28. Screens: P-07 (Peek, Nudge), P-08 (narrative, cousin line), Console nudge overlay and guardian-check indicator. Wireframes: boards `P07-Live`, `P07-Nudge`, `P08-Evidence` (Asian Parent voice and cousin), `P03-Persona` at https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ.

**Owns:** `cloud/src/parentsense_cloud/report/**`, `cloud/src/parentsense_cloud/portal/routes_cmd.py`, `cloud/src/parentsense_cloud/ingest/handler.py` (the async invoke only), `cloud/infra/lambda.tf` (IAM: ingest may invoke report; report reads windows/handins/assignments and writes reports), `backend/parentsense/cloud/handlers.py` (nudge and capture_now), `frontend/src/components/assignments/NudgeOverlay.tsx`, Portal `LivePage.tsx` (Peek and Nudge enabled) and `ReportPage.tsx` (narrative), matching tests.

**Depends on:** WP06, WP07 (command router), WP08 (P-07, P-08), WP09 (`CheckScheduler.request_now`, `by_guardian` in `CheckStatus`). WP10 for hand-in data in the narrative (works without it: no hand-in row).

**Checks:** cloud suite and pyright, backend suite and pyright, Portal and Console checks; deployed (human): one Nudge and one Peek during a running assignment, one report in each persona, recorded in the PR.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Numbers in a report come from `ReportNumbers` only. The model's text must not contain digits; a narrative with a digit, an unknown placeholder or more than 600 characters is discarded and the template is used (`source: "template"`).
- The model gets text only, never images: the numbers, the hand-in verdict fields, material tags from verdicts, assignment title and subject, the persona and `cousin_name`.
- Asian Parent Mode wording: high expectations with care underneath; never insults the child, their body or their intelligence. Use the §7.3 examples as the template lines. Supportive: warm and specific, no comparison with anyone.
- **Cousin (assignment report, Asian Parent Mode only):** `cousin_minutes = round_to_5(on_task_minutes × factor)`, `factor = 1.10 + 0.25 × u`, `u` = the first 8 bytes of `sha256(f"{household_id}:{assignment_id}")` as an integer / 2⁶⁴ (stable on reload; weekly reports, Later, seed by ISO week). Line: "{cousin} did {n} min on the same kind of work." with `cousin_name` or "Your cousin". Footnote, always with the line: "Cousin is fictional. Comparison for fun." Never on the Console.
- Nudge: assignment `ACTIVE` only; 3 per hour per device; message ≤ 80 characters, a preset of the current persona or custom text. Peek: `ACTIVE` only; 6 per hour per device. Both: TTL 30 s; no ack within the TTL → `device_offline`.
- The nudge chirp (`beep_pattern: "nudge"`) plays even with the student's `buzzer_enabled` off during an assignment (spec §5.7); the Console always shows the message.

## Review Focus

- **The model is unavailable or throttled**: the report still appears with template text and the real numbers, `source: "template"`. Pinned in Task 2.
- **Report regenerated after a Redo** (attempt 2 closes): the report for attempt 2 is a new item; attempt 1's stays as it was. Pinned in Task 2.
- **Nudge to an offline desk**: the Portal shows "The desk didn't answer. It may be offline." after 30 s, and the command isn't delivered later (expired on the desk if it reconnects). Pinned in Task 3.
- **Peek while a check is already open**: the desk acks `done` with the open check's `check_id` instead of opening a second check. Pinned in Task 4.

---

### Task 1: Report numbers and the cousin

**Files:**
- Create: `cloud/src/parentsense_cloud/report/{__init__,numbers,cousin}.py`
- Test: `cloud/tests/test_report_numbers.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class ReportNumbers` with `on_task_min`, `screen_min`, `off_task_min`, `break_min`, `unverified_min`, `paused_min`, `offline_min`, `phone_parked_min`, `elapsed_min`, `expected_min`, `off_task_episodes`, `phone_episodes`, `head_down_episodes`, `temperature_c_avg: float | None`, `noise_dbfs_avg: float | None`, `posture_good_pct: int | None`, `completion: Completion | None`, `handin_confidence: float | None`, `late: bool | None`, `finished_early: bool`; `def report_numbers(window: WindowSummary, timeline: Sequence[TimelineItem], handin: HandinVerdict | None, assignment: Assignment) -> ReportNumbers` (minutes = `round(seconds / 60)`); `def placeholders(n: ReportNumbers) -> dict[str, str]` (keys like `{on_task_min}`, `{temperature_c_avg}` formatted "29.6 °C", `None` → the placeholder is unavailable); `def cousin_line(n: ReportNumbers, *, household_id: str, assignment_id: str, cousin_name: str | None) -> tuple[str, str]` (line, footnote).

- [ ] **Step 1: Write the failing tests**:
  - `test_minutes`: a window with on_task 2040 s → `on_task_min == 34`; `temperature_c_avg None` → `placeholders` has no `{temperature_c_avg}`.
  - `test_cousin_range_and_stability`: for 200 random ids, `cousin_minutes / on_task_min` is within 1.10–1.35 (± rounding) and a multiple of 5; the same ids give the same line twice.
  - `test_cousin_name`: `cousin_name="Cousin Bank"` → line starts with "Cousin Bank did"; `None` → "Your cousin did"; footnote is exactly "Cousin is fictional. Comparison for fun."
  - `test_finished_early`: study block 22 of 30 min → `finished_early is True`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the cloud suite and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(report): compute report numbers and the fictional cousin`

### Task 2: Narrative, template fallback and the report Lambda

**Files:**
- Create: `cloud/src/parentsense_cloud/report/{narrative,templates,handler}.py`
- Modify: `cloud/src/parentsense_cloud/ingest/handler.py` (async `lambda.invoke` of `report` with `{assignment_id, attempt}` after a window summary, a hand-in result or a decision), `cloud/infra/lambda.tf` (IAM), `portal/src/pages/ReportPage.tsx` (narrative block, cousin line and footnote in small print)
- Test: `cloud/tests/test_report_narrative.py`, `portal/src/pages/ReportPage.test.tsx` (extend)

**Interfaces:**
- Produces: `TEMPLATES: Mapping[tuple[ReportPersona, AssignmentKind, str], str]` (keys: persona, kind, situation in `{"complete", "partial", "finished_early", "off_task_heavy", "default"}`; texts with placeholders, the Asian Parent ones from §7.3); `def choose_situation(n: ReportNumbers) -> str`; `def render(text: str, values: Mapping[str, str]) -> str | None` (None on an unknown or unavailable placeholder); `def model_narrative(n: ReportNumbers, ctx: NarrativeContext, client: BedrockRuntimeClient, model_id: str) -> str | None` (Converse, forced tool `write_narrative` with `{text: string ≤ 600}`, `temperature 0.4`; returns `None` on error, digits, or render failure); `def build_narrative(...) -> Narrative`; `handler(event, context)` loads the assignment, window (that attempt), timeline and hand-in, writes `reports` (`pk = assignment_id`, `sk = attempt`), never touches other attempts.

- [ ] **Step 1: Write the failing tests**:
  - `test_model_text_rendered`: the stubbed model returns "{on_task_min} minutes on task. Good." → narrative "34 minutes on task. Good.", `source == "model"`.
  - `test_digits_rejected`: model text "34 minutes on task" → template used, `source == "template"`.
  - `test_model_down` (Review Focus): Bedrock raises `ThrottlingException` → template text with the real numbers.
  - `test_asian_finished_early_template`: Asian Parent Mode, study block 22 of 30 → contains "Early is not finished."
  - `test_supportive_has_no_cousin`: `cousin_line is None` for Supportive.
  - `test_attempts_separate` (Review Focus): reports for attempt 1 and 2 are two items; regenerating attempt 2 leaves attempt 1's `generated_at` unchanged.
  - Portal: the narrative renders, and the cousin line shows with its footnote only when present.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the cloud suite, pyright, `terraform validate` in `cloud/infra/`, and the Portal checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(report): write persona narratives with a template fallback`

### Task 3: Commands from the Portal

**Files:**
- Create: `cloud/src/parentsense_cloud/portal/routes_cmd.py`
- Modify: `portal/src/pages/LivePage.tsx` (enable Peek and Nudge; nudge sheet with the persona's four presets and a custom field ≤ 80)
- Test: `cloud/tests/test_cmd.py`, `portal/src/pages/LivePage.test.tsx` (extend)

**Interfaces:**
- Produces: `sendCommand(thing_id, {kind: "nudge" | "capture_now", message?})` → `CommandView` with `status: "sent"`: rejects with 409 "No assignment is running." unless the cloud's latest state is `ACTIVE`, 429 "Nudge limit reached (3 per hour)." / "Peek limit reached (6 per hour).", 422 for a nudge without a message or over 80 characters; writes `commands` (TTL 1 day), publishes `Command` with `expires_at = issued_at + 30 s` on `cmd`. `getCommand(cmd_id)`: the ack status from ingest, or `device_offline` when no ack and `now > expires_at`; for `capture_now` with a `check_id`, the verdict from the timeline once it arrives. `NUDGE_PRESETS: Mapping[ReportPersona, tuple[str, ...]]` from §7.3 (exported to the Portal through the OpenAPI as an enum-free list endpoint `GET /v1/nudge-presets` → `listNudgePresets`).

- [ ] **Step 1: Write the failing tests**:
  - `test_nudge_requires_active`: assignment `SCHEDULED` → 409.
  - `test_rate_limits`: 4th nudge within an hour → 429; 7th peek → 429.
  - `test_offline_after_ttl` (Review Focus): no ack, `getCommand` 31 s later → `device_offline`.
  - `test_command_ttl`: the published `Command.expires_at - issued_at == 30 s`.
  - `test_presets`: Asian Parent Mode presets include "Phone. Now. In the parking spot."
  - Portal: Nudge sends the chosen preset; `device_offline` shows "The desk didn't answer. It may be offline."; a Peek shows "Checking…" then the verdict text ("Writing, 0.86").
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement**; re-export `cloud/openapi/portal.json` and regenerate the Portal client.
- [ ] **Step 4: Run** the cloud and Portal checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): send nudges and peeks to the desk`

### Task 4: Command handlers on the desk

**Files:**
- Create: `backend/parentsense/cloud/handlers.py`, `frontend/src/components/assignments/NudgeOverlay.tsx`
- Modify: `backend/parentsense/runtime.py` (register both handlers), `backend/parentsense/api.py` (`GET /api/nudges/latest` → `getLatestNudge`, `{message, at} | null`), `frontend/openapi.json`, `frontend/src/client/**`, the Console shell (overlay; the check indicator shows "Your guardian asked for a check" when `by_guardian`)
- Test: `tests/test_ps_cmd_handlers.py`, `frontend/src/components/assignments/NudgeOverlay.test.tsx`

**Interfaces:**
- Produces: `def nudge_handler(manager: AssignmentManager, emit: Callable[[EventRecord], None]) -> CommandHandler` (not `ACTIVE` → `not_in_assignment`; else emits an event `GUARDIAN_NUDGE` with the message, `beep: True`, `beep_pattern: "nudge"`, stores it for `getLatestNudge`, returns `done`); `def capture_now_handler(manager: AssignmentManager, scheduler: CheckScheduler) -> CommandHandler` (not `ACTIVE` → `not_in_assignment`; `scheduler.request_now(now, cmd_id=cmd.cmd_id)`; a `CheckBusy` → `done` with the open check's id; returns `done` and sets the ack's `check_id`). Both return `tuple[AckStatus, str | None]` (status, `check_id`), the `CommandHandler` type from WP07.

- [ ] **Step 1: Write the failing tests**:
  - `test_nudge_plays_with_buzzer_off`: `buzzer_enabled` false, assignment active → the fake buzzer plays one 0.08 s chirp; the Console endpoint returns the message.
  - `test_nudge_not_in_assignment` → `not_in_assignment`, no sound.
  - `test_peek_opens_t5`: ack `done` with a `check_id`; the resulting verdict carries the `cmd_id`.
  - `test_peek_while_check_open` (Review Focus): ack `done` with the open check's `check_id`, the scheduler has still one open check.
  - `test_expired_peek`: delivered 40 s after issue → `expired` (WP07 router), no check.
  - Console: the overlay shows the message for 10 s, with the text "From your guardian".
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite, pyright and Console checks. Then deployed (human): during a running assignment send one Nudge and one Peek from P-07, close the assignment, open P-08 in each persona (switch the persona between two assignments). Record outcomes in the PR. That's milestone **M4**: the MVP demo.
- [ ] **Step 5: Commit** `feat(bridge): handle nudges and peeks on the desk`
