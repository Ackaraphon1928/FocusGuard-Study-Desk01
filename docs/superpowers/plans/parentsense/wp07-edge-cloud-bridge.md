# WP07 Edge Cloud Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The desk talks to AWS: a durable outbox publishes what the sharing rules allow, the Shadows feed assignments and family rules into the edge, `cmd` messages reach registered handlers, the device HTTPS API is called through a generated client signed with SigV4, and pairing works from the Console.

**Architecture:** `backend/parentsense/cloud/`. The outbox is a SQLite table; a publisher thread drains it over one MQTT/TLS connection (paho-mqtt, X.509 client certificate, port 8883) and deletes rows only after the broker's PUBACK. The sharing filter decides per message whether it may leave. A Shadow sync applies `settings` and `assignments` deltas to the `AssignmentManager` (WP03) and a `FamilyRulesStore`, then reports. Cloud-facing time comes from the outbox's `ts` (Pi UTC), never from arrival.

**Tech Stack:** Python, paho-mqtt 2 (already a backend dependency), botocore SigV4 (boto3 is already a dependency), httpx, `openapi-python-client`, SQLite, pyright strict, unittest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §4 ownership rules, §6.2, §7.4, §8.1, §9.1 (topics, cadence, "Sent when"), §9.2 (auth), §9.3 (Shadows), §9.6. Flows: Flow 1 steps 5–9 (pairing, D1, D2), D20 (chair link in health). Index: Frozen interfaces (edge settings, topics).

**Owns:** `backend/parentsense/cloud/**`, `backend/parentsense/family.py` (`FamilyRulesStore`), `backend/parentsense/api.py` (`GET /api/pairing` code generation only), `backend/main.py` (start/stop the bridge), `backend/config.py` (`PARENTSENSE_CLOUD_*`), `backend/pyproject.toml` (dev dependency `openapi-python-client`), `tests/test_ps_outbox.py`, `tests/test_ps_sharing.py`, `tests/test_ps_bridge.py`, `tests/test_ps_shadow_sync.py`, `tests/test_ps_cmd.py`, `tests/test_ps_device_client.py`.

**Depends on:** WP00, WP03 merged; WP06 Task 1 merged (`cloud/openapi/device.json`).

**Checks:** backend suite, pyright 0 errors. On the Pi with WP05 applied: the bridge connects, `health` appears in `getDeviceStatus`, and pairing completes (human check, recorded in the PR).

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Raw chair facts, raw IMU samples, MACs, `boot_id`, frames and landmarks are never published (§9.1).
- `health` never carries occupancy.
- The bridge never blocks the engine tick: publishing, Shadow I/O and HTTPS run on their own threads; the tick only enqueues.
- With `PARENTSENSE_CLOUD_ENABLED=false` nothing connects and nothing is enqueued.

**Notes from the WP00 review (read before Task 1):** an `update/delta` message carries only the *changed* part of `desired`, so it doesn't parse as `SettingsDesired`/`AssignmentsDesired`. Use a delta only as a trigger: parse the full `state.desired` from `get/accepted` (or `current.state.desired` from `update/documents`) and pass that to `apply_settings`/`apply_assignments`. Decide and test a policy for one invalid item (report it and skip it, never drop the whole document). Shadows drop null attributes; the contracts already default those fields to `None`. See `contracts/README.md` "How to parse".

## Review Focus

Pinned here: index item 3 (outbox replay order, Task 1) and item 4 (Shadow change during a running assignment, Task 4).

---

### Task 1: Durable outbox

**Files:**
- Create: `backend/parentsense/cloud/{__init__,outbox}.py`
- Test: `tests/test_ps_outbox.py`

**Interfaces:**
- Produces: `class Outbox` with `__init__(self, path: Path, *, max_rows: int = 50_000)`, `enqueue(self, topic: str, message: Envelope, *, qos: Literal[0, 1]) -> None` (QoS 0 rows are dropped first when full; QoS 1 rows are never dropped silently: when full, the oldest QoS 1 row is dropped and counted in `dropped`), `peek(self, limit: int) -> list[OutboxRow]` (oldest first), `ack(self, row_ids: Sequence[int]) -> None`, `depth(self) -> int`, `dropped(self) -> int`. `OutboxRow(id, topic, payload_json, qos, enqueued_at)`.

- [ ] **Step 1: Write the failing tests**: enqueue three, `peek(2)` returns the first two in order; `ack` removes only those; a reopened outbox keeps unacked rows (`test_survives_restart`); `test_replay_keeps_message_ts` (Review Focus 3): the payload of a row enqueued at ts T still says T when peeked an hour later; full outbox drops QoS 0 before QoS 1.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): add the durable outbox`

### Task 2: Sharing filter and publishers

**Files:**
- Create: `backend/parentsense/cloud/{sharing,publishers}.py`
- Test: `tests/test_ps_sharing.py`

**Interfaces:**
- Produces:
  - `class SharingFilter` with `allow(self, topic: DeviceTopic, *, in_assignment: bool, self_sharing: Mapping[str, bool], sharing_paused: bool) -> bool` implementing §9.1 "Sent when" (MVP: topics 1–4 only in an assignment and not `PAUSED`; `assignment` and `health` always; `session` only with `self_sharing.session_reports`), and `guardian_lines(self, …) -> list[str]` used by `GET /api/guardian-view` (WP03's `shares`).
  - `class Publishers` with `__init__(self, outbox: Outbox, sharing: SharingFilter, thing_id: str, source: Source)` and `on_tick(self, now: datetime, state: RuntimeState, ctx: PublishContext) -> None`, applying the §9.1 cadences: environment every 10 s while occupied and 60 s otherwise; posture on label change and every 5 s while occupied; chair on occupancy change and per motion episode; health every 60 s. `on_transition(self, t: Transition) -> None` enqueues an `AssignmentMessage` (QoS 1). `on_verdict(self, v: Verdict, ctx: PublishContext) -> None` enqueues an `ActivityMessage` (QoS 1) when the sharing filter allows `activity` (used by WP09). `PublishContext(assignment_id, attempt, in_assignment, paused, clock_synced, self_sharing, sharing_paused)`.
  - Every message gets a fresh `event_id` (UUID4) and `ts` = `now`.

- [ ] **Step 1: Write the failing tests**: environment during an assignment every 10 s while occupied (6 messages in 60 ticks), none in self time; posture enqueued on `GOOD → SLOUCH` immediately; while `PAUSED` no topic 1–4 messages but `assignment` transitions still go out; `health` has no `occupied` field; `source` is `simulator` in demo mode with `PARENTSENSE_DEV`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): filter and schedule what the desk shares`

### Task 3: MQTT connection to IoT Core

**Files:**
- Create: `backend/parentsense/cloud/bridge.py`
- Test: `tests/test_ps_bridge.py` (a fake paho client; plus the existing private loopback `mosquitto` pattern from `tests/test_chair_broker.py` when `mosquitto` is installed, TLS off)

**Interfaces:**
- Produces: `class CloudBridge` with `__init__(self, *, endpoint: str, thing_id: str, cert_dir: Path, outbox: Outbox, client_factory: Callable[[], MqttClient] = …)`, `start()`, `stop()`, `subscribe(self, topic: str, handler: Callable[[str, bytes], None]) -> None`, `publish_now(self, topic: str, payload: bytes, qos: int) -> None` (Shadow updates and acks bypass the outbox), property `status -> Literal["off", "connecting", "connected", "offline"]`. Client id = thing name; TLS with `certificate.pem.crt`, `private.pem.key`, `AmazonRootCA1.pem`; drain loop sends up to 20 rows per cycle and acks a row only on PUBACK (QoS 1) or after send (QoS 0); reconnect with backoff 1 s → 60 s.

- [ ] **Step 1: Write the failing tests**: rows are acked only after the fake client reports the publish complete; a disconnect mid-drain leaves unacked rows for the next connection; status goes `connecting → connected → offline` on a dropped connection; with the loopback broker, a subscriber receives three outbox rows in order.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): connect to AWS IoT Core and drain the outbox`

### Task 4: Shadow sync and family rules on the edge

**Files:**
- Create: `backend/parentsense/cloud/shadows.py`, `backend/parentsense/family.py`
- Test: `tests/test_ps_shadow_sync.py`

**Interfaces:**
- Produces:
  - `class FamilyRulesStore` (in `ps_kv`): `get() -> FamilyRules | None`, `set(rules: FamilyRules) -> None`, `paired() -> tuple[str, str] | None` (household id, student id). WP03's `GET /api/family-rules` and `GET /api/guardian-view` read it.
  - `class ShadowSync` with `__init__(self, bridge: CloudBridge, manager: AssignmentManager, rules: FamilyRulesStore, thing_id: str)`, `start()` (subscribe to `…/shadow/name/settings/update/delta`, `…/assignments/update/delta`, and the `get/accepted` topics; publish `get` on connect), `apply_settings(self, desired: SettingsDesired, now: datetime) -> SettingsReported`, `apply_assignments(self, desired: AssignmentsDesired, now: datetime) -> AssignmentsReported`, `report_pairing(self, code_hash: str, expires_at: datetime) -> None`.
  - Assignment rules: new items → `manager.upsert_from_cloud`; `cancelled` → `manager.cancel` (a running one closes its window with end state `CANCELLED`); `decisions` → `manager.apply_decision`; an id the edge doesn't know → ignored and listed in `reported.unknown` (extra field, `Reported` models ignore extras); `reported.version = desired.version`; `reported.states` for every known id.
  - Family rules apply from the next assignment when one is running (§6.7 "applies from the next assignment"): store them as `pending` and switch at the next `start`.

- [ ] **Step 1: Write the failing tests** (Review Focus 4): cancel of an `ACTIVE` item → `CANCELLED` transition with a window summary; a `due_by` edit of an `ACTIVE` item updates `due_by` but not `start_after`; a REDO decision for an unknown id lands in `reported.unknown` and nothing else changes; new family rules during an assignment don't change `get()` until the next `start`; reported `version` equals desired after apply.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): sync assignments and family rules from the Shadows`

### Task 5: Commands

**Files:**
- Create: `backend/parentsense/cloud/commands.py`
- Test: `tests/test_ps_cmd.py`

**Interfaces:**
- Produces: `CommandHandler = Callable[[Command, datetime], tuple[AckStatus, str | None]]` (status and an optional `check_id` for the ack); `class CommandRouter` with `register(kind: CommandKind, handler: CommandHandler) -> None` and `handle(self, raw: bytes, now: datetime) -> CommandAck` (parse; `expires_at < now` → `expired`; no handler → `rejected`; otherwise the handler's status and `check_id`) and publishes the ack on `cmd/ack` (QoS 1, through the outbox). WP11 registers `capture_now` (Peek, using WP09's `CheckScheduler.request_now`) and `nudge`. `calibrate_posture` (D21) is Later: it stays unregistered, so it is acked `rejected`.

- [ ] **Step 1: Write the failing tests**: an expired command → `expired` ack and the handler isn't called; an unknown kind → `rejected`; a registered handler returning `not_in_assignment` → that ack; malformed JSON → no crash, logged, no ack.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): route guardian commands to desk handlers`

### Task 6: Generated device client with SigV4

**Files:**
- Create: `backend/parentsense/cloud/device_client/**` (generated: `openapi-python-client generate --path cloud/openapi/device.json --output-path backend/parentsense/cloud/device_client --overwrite`), `backend/parentsense/cloud/credentials.py`, `scripts/gen_device_client.sh`
- Test: `tests/test_ps_device_client.py`

**Interfaces:**
- Produces: `class IotCredentials` with `__init__(self, endpoint: str, role_alias: str, thing_id: str, cert_dir: Path)` and `get(self, now: datetime) -> Credentials` (GET `https://<endpoint>/role-aliases/<alias>/credentials` with the client certificate and header `x-amzn-iot-thingname`; cached until 5 min before expiry); `class SigV4Auth(httpx.Auth)` signing for service `execute-api` and the configured region with botocore; `def device_api(base_url: str, creds: IotCredentials) -> AuthenticatedClient` returning the generated client with that auth. CI check: regenerating produces no diff.

- [ ] **Step 1: Write the failing tests**: with a fake credentials endpoint (httpx `MockTransport`), two calls within the validity fetch credentials once; a signed request carries `Authorization: AWS4-HMAC-SHA256 …` and `x-amz-security-token`; the generated `create_evidence` function exists and posts to `/v1/devices/desk001/evidence`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement**, generate the client.
- [ ] **Step 4: Run** tests and pyright (exclude the generated folder from strict checks with a pyright `exclude` only if it fails strict; prefer fixing via generator config). Expected: PASS.
- [ ] **Step 5: Commit** `feat(bridge): call the device API through a generated SigV4 client`

### Task 7: Pairing on the edge and wiring

**Files:**
- Modify: `backend/parentsense/api.py` (`GET /api/pairing`: when the PIN is set and the desk isn't paired, generate an 8-character code from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`, shown as `XXXX-XXXX`, valid 10 min; report `sha256(code)` with `ShadowSync.report_pairing`; a new code on request; once paired, return `paired: true` with household and student names), `backend/parentsense/runtime.py` (build outbox, bridge, publishers, Shadow sync, command router when `PARENTSENSE_CLOUD_ENABLED`; hook `Publishers.on_tick` into `tick` and `on_transition` into the manager), `backend/main.py` (stop the bridge on shutdown), `backend/API.md`
- Test: `tests/test_ps_bridge.py` (extend)

- [ ] **Step 1: Write the failing tests**: `GET /api/pairing` before the PIN → `code: null`; after the PIN → a code matching `^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$` and one pairing report with the code's hash; a second call within 10 min returns the same code; after `apply_settings` with `household_id` and `student_id` → `paired: true`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite and pyright. Expected: PASS. Then on the Pi (human): set the `PARENTSENSE_*` variables from the Terraform outputs, pair from the Portal (or with `curl` to `pairDevice`), create an assignment in the cloud and see it on the Console. That's milestone **M2** together with WP08.
- [ ] **Step 5: Commit** `feat(bridge): pair the desk and run the cloud bridge in the backend`
