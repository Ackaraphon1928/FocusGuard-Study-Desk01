# WP06 Cloud API and Ingest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The cloud side of the MVP loop: households, pairing, assignments pushed to the desk's Shadow, family rules with persona presets, message ingest with the spec's acceptance rules, device status and the report read model.

**Architecture:** One Python package `parentsense-cloud` (`cloud/`), with a subpackage per Lambda. Two FastAPI apps, each exported to OpenAPI: `portal` (Cognito JWT, spec §9.4) and `device` (IAM, spec §9.2). Lambdas run them through Mangum. `ingest` and `pairing` are plain handlers for IoT rule events. Shared code in `common/` (settings, DynamoDB repositories, IoT data plane, authorization). Tests use moto; nothing needs AWS credentials.

**Tech Stack:** Python 3.12, FastAPI, Mangum, boto3, httpx (InfluxDB writes), `parentsense_contracts`, moto, pyright strict, unittest, uv.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §6.1, §7.3 (presets), §7.4, §8.2, §9.1 (ingest rules), §9.2, §9.3, §9.4, §10. Flows: Flow 1 (pairing), Flow 2 (create assignment), Flow 5 (report and decision), D2 (pairing code hash), D10 (Redo note). Index: Frozen interfaces (tables, OpenAPI files, Terraform handler names).

**Owns:** `cloud/pyproject.toml`, `cloud/uv.lock`, `cloud/Makefile`, `cloud/src/parentsense_cloud/{__init__,openapi}.py`, `cloud/src/parentsense_cloud/{common,portal,device,ingest,pairing}/**`, `cloud/openapi/{portal,device}.json`, `cloud/tests/**`. Not owned: `vision/` (WP09), `handin/` (WP10), `report/` and `portal/cmd.py` (WP11).

**Checks:** from the repo root: `uv run --project cloud --locked python -m unittest discover -s cloud/tests -v`, `uv run --project cloud --locked pyright -p cloud` (0 errors), `uv run --project cloud --locked python -m parentsense_cloud.openapi && git diff --exit-code cloud/openapi`.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Every Portal route checks household → device on the server (`require_household`, `require_device`); a user of another household gets **404**, never 403, so ids don't leak.
- Shadow writes only through `common/iot.py`; the cloud never publishes on a device topic except `cmd` (WP11) and `handin/result` (WP10).
- In the MVP the ingest **rejects self-time messages** (topics 1–3 and 6 without `assignment_id`): self-time sharing is "Later" (spec §13.1).
- `source=simulator` is accepted only when `STAGE == "dev"`.
- Logs never contain payload bodies or images (spec §10 Observability): log ids, topic names, decisions only.

**Notes from the WP00 review (read before Task 1):** contracts models are `strict=True`, so (a) don't use them directly as FastAPI request-body parameters (FastAPI validates the decoded dict in Python mode, and strict rejects str→enum/datetime and list→tuple): read the raw body and call `Model.model_validate_json`, or declare a non-strict request model; response models are fine; (b) parse DynamoDB items with `Model.model_validate(item, strict=False)`. Shadow `desired` objects **merge**: rebuilding the document doesn't remove old `decisions` keys, so set removed keys to `null` explicitly. Shadows drop null attributes (the contracts default those fields to `None`). Trim `items` until `assignments_shadow_fits()` is true; 20 items don't always fit (80-char Thai titles fit about 13). `HandinResultMessage` published by the cloud must still fill `source` and `clock_synced`. See `contracts/README.md` "How to parse".

## Review Focus

Pinned here: index item 3 (duplicate and out-of-order replay, Task 5). Also: a guardian edits an assignment that is already `ACTIVE` on the desk; the API accepts title and `due_by` edits and rejects `start_after` changes with 409 "The assignment has already started." (Task 4).

---

### Task 1: Package skeleton and the frozen APIs

**Files:**
- Create: `cloud/pyproject.toml` (deps: `fastapi`, `mangum`, `boto3`, `httpx`, `parentsense-contracts` as a path dependency `../contracts`; dev: `moto[dynamodb,s3,iot,iotdata]`, `pyright==1.1.414`), `cloud/pyrightconfig.json`, `cloud/src/parentsense_cloud/{portal,device}/{__init__,app,views,handler}.py`, `cloud/src/parentsense_cloud/openapi.py`, `cloud/openapi/{portal,device}.json`, `cloud/Makefile`
- Test: `cloud/tests/test_openapi.py`

**Interfaces:**
- Produces, Portal app (`portal/app.py`, `def create_portal_app() -> FastAPI`), MVP routes of §9.4 with operation ids: `getMe`, `createHousehold`, `listStudents`, `createStudent`, `pairDevice`, `getDeviceStatus`, `listAssignments`, `createAssignment`, `updateAssignment`, `cancelAssignment`, `getReport`, `getHandin`, `decideHandin`, `listEvidence`, `deleteEvidence`, `getSettings`, `updateSettings`, `sendCommand`, `getCommand`, `getWeekly` (Later; declared, returns 501). Response models in `portal/views.py`: `Me`, `Household`, `Student`, `DeviceStatus` (`online: bool`, `last_seen: AwareDatetime | None`, `health: HealthMessage | None`, `current: AssignmentSummary | None`, `live: LiveSnapshot`), `AssignmentListItem` (`Assignment` + `sync: Literal["waiting_for_desk", "synced"]`), `Report` (`assignment: Assignment`, `windows: list[WindowSummary]`, `timeline: list[TimelineItem]`, `handin: HandinVerdict | None`, `narrative: Narrative | None`, `evidence: list[EvidencePhotoView]`), `SettingsView` (`rules: FamilyRules`, `custom: bool`, `sync: Literal["waiting_for_desk", "applied"]`), `CommandView` (`cmd_id`, `kind: CommandKind`, `status: AckStatus | Literal["sent", "device_offline"]`, `issued_at`, `check_id: str | None`, `verdict: Verdict | None`), `AssignmentSummary` (`assignment_id`, `title`, `kind`, `state`, `attempt`, `started_at: AwareDatetime | None`, `totals: LedgerTotals | None`, `current_label: ActivityLabel | None`, `provisional: bool`), `LiveSnapshot` (latest `EnvironmentMessage`, `PostureMessage`, `ChairMessage`, each `| None`), `TimelineItem` (`ts`, `kind: Literal["verdict", "transition", "episode", "evidence"]`, `verdict: Verdict | None`, `state: AssignmentState | None`, `evidence_id: str | None`, `text: str`), `EvidencePhotoView` (`EvidencePhoto` + `url: str | None`, a presigned GET valid 10 min), `Narrative` (`persona: ReportPersona`, `text: str`, `source: Literal["model", "template"]`, `cousin_line: str | None`, `footnote: str | None`, `generated_at`).
- Produces, device app (`device/app.py`, `def create_device_app() -> FastAPI`), every §9.2 route with operation ids `visionCheck`, `createHandin`, `submitHandin`, `createEvidence`, `disputeEvidence`, request and response models exactly as the §9.2 JSON.
- Produces: `python -m parentsense_cloud.openapi` writes both files (sorted keys, 2-space indent). `make -C cloud package` builds `cloud/dist/lambda.zip` for arm64 (`uv export --no-dev --frozen` → `pip install --platform manylinux2014_aarch64 --only-binary=:all: --target cloud/build` → zip with `src/`).
- All handlers raise `HTTPException(501)` in this task.

- [ ] **Step 1: Write the failing tests**: both exported documents contain every operation id above; `Report` and `DeviceStatus` schemas exist; the committed files equal a fresh export.
- [ ] **Step 2: Run** the checks. Expected: FAIL.
- [ ] **Step 3: Implement**, export, commit the OpenAPI files.
- [ ] **Step 4: Run** the checks and `make -C cloud package`. Expected: PASS; `cloud/dist/lambda.zip` exists.
- [ ] **Step 5: Commit** `feat(cloud): freeze the Portal and device APIs` — tell the WP07, WP08, WP09 and WP10 owners.

### Task 2: Settings, repositories and authorization

**Files:**
- Create: `cloud/src/parentsense_cloud/common/{config,ddb,iot,auth,errors}.py`, `cloud/tests/base.py` (moto fixtures: creates the 14 tables with the index's keys, a fake user)
- Test: `cloud/tests/test_auth.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class CloudConfig` from env (`STAGE`, `TABLE_*`, `MEDIA_BUCKET`, `INFLUX_URL`, `INFLUX_TOKEN_PARAMETER`, `IOT_DATA_ENDPOINT`, `BEDROCK_*`); `def load_config() -> CloudConfig`
  - `class Tables` with one small repository per table (`households`, `memberships`, `students`, `devices`, `pairing_codes`, `assignments`, `windows`, `timeline`, `handins`, `evidence`, `reports`, `commands`, `ingest_dedupe`, `audit`), each with typed `get`/`put`/`query` methods returning contracts or view models
  - `class Shadows` (`get_settings(thing) -> tuple[SettingsDesired | None, SettingsReported | None]`, `put_settings_desired(thing, doc)`, `get_assignments(thing)`, `put_assignments_desired(thing, doc)`) over the `iot-data` client
  - `def current_user(request: Request) -> str` (the JWT `sub` from `request.scope["aws.event"]["requestContext"]["authorizer"]["jwt"]["claims"]`; when `STAGE == "test"`, the header `X-Test-User`); dependencies `require_household(household_id)`, `require_device(thing_id) -> DeviceRow`; `class NotFoundError` → 404

- [ ] **Step 1: Write the failing tests**: a member reads their household (200); another user gets 404; a device of another household is 404; without the test header (and no JWT) → 401.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): add repositories, Shadow access and household authorization`

### Task 3: Households, students and pairing

**Files:**
- Create: `cloud/src/parentsense_cloud/portal/routes_household.py`, `cloud/src/parentsense_cloud/pairing/{__init__,handler}.py`
- Test: `cloud/tests/test_pairing.py`

**Interfaces:**
- Produces: `createHousehold` (name, timezone default `Asia/Bangkok`; creator gets a `guardian` membership), `createStudent` (display name, grade `P1`–`P6` → `elementary`, `M1`–`M3` → `lower_secondary`), `getMe`; `pairing.handler.handler(event)` stores `{code_hash → thing_id}` with TTL `expires_at` from the Shadow `pairing` report, and creates the `devices` row (unpaired) if it doesn't exist yet, so the desk's `health` messages are accepted from then on; `pairDevice(household_id, {code, student_id})`: normalise the code (upper case, drop `-` and spaces), `sha256` hex, look it up; on success write the device row (household, student), set the settings Shadow desired to `{household_id, student_id, family: default_rules(age_profile), config_version: 1}`, delete the code; wrong or expired code → 404 "No desk with that code"; more than 5 failed tries per household in 10 min → 429; a desk already paired to another household → 409.

- [ ] **Step 1: Write the failing tests**: household + student; pairing handler event stores the hash; `pairDevice` with `"k7q2-m9xd"` for code `K7Q2M9XD` succeeds and the Shadow desired has `family.age_profile == "lower_secondary"` for an `M2` student; expired code → 404; 6th wrong try → 429; already paired elsewhere → 409.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): create households and students, and pair a desk by code`

### Task 4: Assignments and family rules through the Shadows

**Files:**
- Create: `cloud/src/parentsense_cloud/portal/routes_assignments.py`, `cloud/src/parentsense_cloud/portal/routes_settings.py`, `cloud/src/parentsense_cloud/common/shadow_builder.py`
- Test: `cloud/tests/test_assignments.py`, `cloud/tests/test_settings.py`

**Interfaces:**
- Produces:
  - `def build_assignments_desired(items: Sequence[Assignment], decisions: Mapping[str, Decision], cancelled: Sequence[str], *, now: datetime, version: int) -> AssignmentsDesired`: non-terminal items whose `due_by` (plus 24 h when `allow_late`) is after `now` and whose `start_after` is within the next 24 h, earliest `due_by` first, at most 20; raises `ValueError` if `assignments_shadow_fits` fails.
  - `createAssignment` (validates with the contracts `Assignment`; `repeat` must be `null` in the MVP → 422), `listAssignments` (sync status: `synced` when the reported `version` ≥ the version that first included the item), `updateAssignment` (title, subject, `due_by`, `expected_minutes`, hand-in fields; `start_after` change on an `ACTIVE`/`PAUSED` item → 409 "The assignment has already started."), `cancelAssignment` (adds the id to `cancelled`), `decideHandin` (ACCEPT, or REDO with `due_by` and optional `note` ≤ 140 → `decisions`). Each write rebuilds the desired document with `version + 1`.
  - `getSettings` / `updateSettings`: when `report_persona` changes, apply `apply_persona()` first and then the other submitted fields; `custom` from `is_custom()`; `sync` is `applied` when reported `config_version` equals desired.

- [ ] **Step 1: Write the failing tests**: create → Shadow desired has the item and `version == 1`, list shows `waiting_for_desk`, after writing a reported `version == 1` it shows `synced`; 21 items → only the 20 earliest are in the Shadow; editing `start_after` of an `ACTIVE` item → 409; cancel → id in `cancelled`; REDO without `due_by` → 422; `updateSettings({"report_persona": "asian_parent"})` → `spot_checks == "frequent"`, both evidence photo switches on, `custom is False`; then `updateSettings({"spot_checks": "normal"})` → `custom is True`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): push assignments and family rules to the desk Shadows`

### Task 5: Ingest

**Files:**
- Create: `cloud/src/parentsense_cloud/ingest/{__init__,handler,rules,influx}.py`
- Test: `cloud/tests/test_ingest.py`

**Interfaces:**
- Consumes: IoT rule events `{…payload fields, "thing_id": "desk001", "topic_name": "environment"}`; `cmd/ack` events from the second rule.
- Produces: `def handler(event: dict[str, object], context: object) -> None`; `def accept(msg: Envelope, *, device: DeviceRow | None, assignment: Assignment | None, stage: str) -> Rejection | None` in `rules.py`, where `Rejection` is a `StrEnum` (`unknown_device`, `simulator`, `self_time`, `unknown_assignment`, `outside_window`, `duplicate`); `class InfluxWriter(url: str, token: str)` with `write(lines: list[str]) -> None` (POST `/api/v2/write?org=parentsense&bucket=desk&precision=s`, `Authorization: Token …`), line format `<topic>,thing=<thing>,assignment=<id> <field>=<value>,… <epoch_s>`, `None` fields omitted (never written as 0).
- Effects per topic: `environment`/`posture`/`chair` → Influx and the device row's `live` map (latest per topic); `activity` → `timeline` item; `assignment` → assignment state in the `assignments` table, and on a `summary` the `windows` item keyed by `attempt`; `health` → device `last_seen` and `health`; `cmd/ack` → `commands` status. Dedupe: conditional put of `event_id` into `ingest_dedupe` (7-day TTL) before any effect.
- Window rule (§9.1): accept when `start_after − 10 min ≤ ts ≤ due_by (+ 24 h if allow_late)`.

- [ ] **Step 1: Write the failing tests**:
  - `test_duplicate_applied_once` (Review Focus 3): the same `activity` message twice → one `timeline` item.
  - `test_out_of_order_replay` (Review Focus 3): `assignment` messages with states `ACTIVE` (ts 17:05) and `FINISHED` (ts 17:50) delivered in reverse order → the stored state is `FINISHED` (the item keeps the latest `ts`, an older message never overwrites a newer one).
  - `test_window_rule`: ts 16:49 for `start_after` 17:00 → `outside_window`; 16:51 → accepted; with `allow_late` 23 h after `due_by` → accepted.
  - `test_simulator_rejected_in_prod` and accepted when `STAGE == "dev"`.
  - `test_self_time_rejected`: `environment` without `assignment_id` → `self_time`.
  - `test_none_not_written`: `temperature_c=None` produces a line without `temperature_c`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): ingest desk messages with dedupe and window checks`

### Task 6: Device status and the report read model

**Files:**
- Create: `cloud/src/parentsense_cloud/portal/routes_status.py`, `cloud/src/parentsense_cloud/portal/routes_report.py`
- Test: `cloud/tests/test_status_report.py`

**Interfaces:**
- Produces: `getDeviceStatus` (`online` = `last_seen` within 120 s; `current` = the `ACTIVE`/`PAUSED` assignment with its latest totals; `live` from the device row; an overdue assignment on an offline desk is shown with `provisional: true` and state `OVERDUE`, per §3.2), `getReport` (assignment, all `windows` by attempt, `timeline` for the latest attempt, hand-in and narrative when present, evidence list empty until WP10).

- [ ] **Step 1: Write the failing tests**: last health 60 s ago → online; 200 s ago → offline; a `SCHEDULED` assignment past `due_by` on an offline desk → `provisional` `OVERDUE`; a report with two attempts returns both windows and the timeline of attempt 2 only.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): serve device status and assignment reports`

### Task 7: Deploy and smoke test (human with AWS credentials)

- [ ] **Step 1:** `make -C cloud package`, then from `cloud/infra/`: `terraform apply -var lambda_zip=../dist/lambda.zip -var alert_email=…`.
- [ ] **Step 2:** Create a user in the Cognito pool (`aws cognito-idp admin-create-user` + set a password), get a token (`aws cognito-idp initiate-auth`), call `GET /v1/me` on `portal_api_url`. Expected: 200 with an empty household list.
- [ ] **Step 3:** Publish one `health` message to `parentsense/v1/desk001/health` with `aws iot-data publish` and see `last_seen` set (`getDeviceStatus`). Record results in the PR.
- [ ] **Step 4: Commit** any README fixes: `docs(cloud): record the deploy and smoke-test steps`.
