# ParentSense v3 Implementation Plan (index)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement one work package task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the ParentSense MVP (spec §13.1): a guardian assigns work from the Portal, the desk runs and verifies it, the student hands it in, and the guardian reads a persona report.

**Architecture:** The edge (the existing FocusGuard backend on the Pi) owns every real-time decision. The cloud (AWS, Terraform) stores, relays and runs the AI calls. Two frontend apps: the Student Console (`frontend/`, served by the Pi) and the Guardian Portal (`portal/`, static on S3 + CloudFront). Every HTTP API is FastAPI with typed responses; every caller uses a generated client. Shared payloads live in one Python package, `contracts/`.

**Tech Stack:** Python 3.11+, FastAPI, pydantic v2, SQLite, uv, pyright strict; React 19, TypeScript, Vite, TanStack Query, `@hey-api/openapi-ts`; AWS IoT Core, Lambda (Python, arm64), API Gateway HTTP API, Cognito, DynamoDB, S3, CloudFront, Bedrock, InfluxDB v2 on EC2; Terraform ≥ 1.10.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` (source of truth), with `docs/ParentSense_User_Flows.md` (screens, copy, error cases), `docs/ARCHITECTURE.md` (components) and the wireframes (https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ). Where the plan and the spec disagree, the spec wins; report the conflict in your PR.

---

## How to use this plan

The work is split into **work packages (WPs)**. Each WP is one file in `docs/superpowers/plans/parentsense/`, one branch and one PR to `master`. A WP file is self-contained: it lists the spec sections to read, the files it owns, the interfaces it consumes and produces, and its tasks. Give one WP to one worker (a person, Claude, Codex or agy).

**Rules for every worker**

1. Branch `wp/<NN>-<slug>` from the latest `master`. Touch only the files your WP owns; if you must change a file owned by another WP, say so in the PR description.
2. Work task by task. Each task follows the **task cycle**: write the listed tests → run them and see them fail → implement the listed signatures → run them and see them pass, plus the WP's checks → commit with the given message.
3. Never change a **frozen interface** (below) inside a WP. If one is wrong, open a small PR against `contracts/` or this file first.
4. Definition of done for a WP: every task checked; the WP's checks pass; `uv run --project backend --locked pyright -p backend` reports 0 errors when backend code changed; frontend `typecheck`, `lint`, `test` pass when frontend code changed; the PR description lists what was verified on real hardware and what was not.

**Claiming a WP (lock) — do this before any work.** A WP is taken when *any* of these exists; never start a WP that is taken.

0. GitHub issue (the shared ledger): each WP has an issue labelled `parentsense-wp`; its **assignee owns the WP**. The board [`parentsense/CLAIMS.md`](parentsense/CLAIMS.md) mirrors the issues. Check: `gh issue list --label parentsense-wp --state all`. To claim, assign yourself (`gh issue edit <n> --add-assignee @me`), then do steps 1–2 and update your row in `CLAIMS.md`.
1. Local lock (every agent on this machine, every worktree): `mkdir` is atomic, so only one agent can create it.
   ```sh
   LOCKS="$(cd "$(git rev-parse --git-common-dir)" && pwd)/wp-locks"; mkdir -p "$LOCKS"
   ls "$LOCKS"; cat "$LOCKS"/*/owner 2>/dev/null        # who holds what
   mkdir "$LOCKS/wp<NN>" && printf 'wp: <NN>-<slug>\nowner: <who>\nclaimed_at: %s\n' "$(date -u +%FT%TZ)" > "$LOCKS/wp<NN>/owner"
   ```
   If `mkdir` fails, the WP is taken: pick another.
2. Remote lock (friends on other machines): `git ls-remote --heads origin 'wp/*'` — an existing `wp/<NN>-<slug>` branch means taken. After the local lock succeeds, create the branch and push it at once: `git push -u origin wp/<NN>-<slug>`.
3. Release: when the PR merges or you abandon the WP, `rm -r "$LOCKS/wp<NN>"` (and delete the remote branch if abandoned).

**Prompt to hand a WP to an agent** (Codex, agy, Claude):

```
Read CLAUDE.md (workspace and repo), docs/superpowers/plans/2026-11-30-parentsense-plan.md
(the index: global constraints and frozen interfaces), then
docs/superpowers/plans/parentsense/<WP file>. Claim it first with the lock steps
in the index ("Claiming a WP"); if it is already locked, stop. Implement that WP only, task by task,
following its task cycle. Read the spec sections the WP lists before coding.
Branch: wp/<NN>-<slug>. Don't touch files outside the WP's "Owns" list.
Stop and report if a frozen interface doesn't fit.
```

---

## Work packages

| WP | File | What | Depends on | Who fits |
|---|---|---|---|---|
| **00** | `wp00-contracts.md` | `contracts/` package: enums, models, state transitions, persona presets, MQTT/Shadow/cmd payloads | — | Any agent |
| **01** | `wp01-local-openapi-client.md` | Typed responses on today's Pi backend, OpenAPI export, generated Console client, CI workflow | — | Any agent |
| **02a** | `wp02a-pi-bench.md` | Bench the Pi hardware and record measured results | — | **Human with the Pi** |
| **02b** | `wp02b-posture-contract.md` | `PostureModel` contract (spec §5.0), MediaPipe adapter, pan tracker on the contract | — | Agent, then Pi check by a human |
| **03** | `wp03-edge-assignments.md` | `AssignmentManager`, `EvidenceLedger`, `WindowLock`, PIN, local API, fixture loader | 00 (01 for the client) | Agent (largest edge WP) |
| **04** | `wp04-console-assignments.md` | Console screens C-00 (PIN), C-01, C-02, C-03, C-04, C-10, C-12, C-13 | 01, 03 Task 1 (API frozen) | Agent with UI strength |
| **05** | `wp05-cloud-infra.md` | Terraform: state, budget, IoT, DynamoDB, S3, InfluxDB EC2, Cognito, API Gateway, Lambda shells, Portal hosting | — | Agent writes, **human applies** (AWS credentials) |
| **06** | `wp06-cloud-api-ingest.md` | `cloud/` package: Portal API, device API, ingest and pairing Lambdas | 00; 05 for deploy | Agent |
| **07** | `wp07-edge-cloud-bridge.md` | Outbox, sharing filter, IoT MQTT bridge, Shadow sync, `cmd` dispatch, device API client with SigV4, pairing on the edge | 00, 03, 06 Task 1 (device OpenAPI) | Agent |
| **08** | `wp08-portal.md` | `portal/` app: sign-in, household, pairing, rules with personas, assignments, live status, report | 06 Task 1 (portal OpenAPI) | Agent with UI strength |
| **09** | `wp09-activity-cascade.md` | Checks (T1, T4, T5, T6), desk crop, vision-check Lambda, `ACTIVITY_SOURCE`, bracketing, enforcement buzzer, beep patterns | 03, 07; 05 for deploy | Agent |
| **10** | `wp10-handin-evidence.md` | Photo hand-in and mark as done, hand-in Lambda, Accept/Redo, evidence photos with dispute | 03, 04, 07, 08 | Agent |
| **11** | `wp11-reports-nudge.md` | Report Lambda (numbers + persona narrative + cousin + template fallback), Nudge and Peek end to end | 06, 07, 08, 09 | Agent |

```mermaid
flowchart LR
  W00[00 contracts] --> W03[03 edge assignments]
  W01[01 local OpenAPI] --> W04[04 Console screens]
  W03 --> W04
  W00 --> W06[06 cloud API + ingest]
  W05[05 Terraform] -.deploy.-> W06
  W03 --> W07[07 edge cloud bridge]
  W06 --> W07
  W06 --> W08[08 Portal]
  W03 --> W09[09 activity cascade]
  W07 --> W09
  W07 --> W10[10 hand-in + evidence]
  W04 --> W10
  W08 --> W10
  W09 --> W11[11 reports + nudge]
  W08 --> W11
  W02a[02a Pi bench] -.informs.-> W09
  W02b[02b posture contract] -.-> W09
```

**Waves** (everything in a wave can run in parallel):

| Wave | WPs | Milestone when the wave is merged |
|---|---|---|
| 1 | 00, 01, 02a, 02b, 05 | Contracts, generated client, bench numbers, cloud resources exist |
| 2 | 03, 06 | **M1:** an assignment from a local fixture runs on the Pi with a live ledger (`no_check` time) and a working lock |
| 3 | 04, 07, 08 | **M2:** a guardian creates an assignment in the Portal, the desk runs it, the report shows the ledger |
| 4 | 09, 10 | **M3:** checks verify time, the student hands in a photo, evidence photos appear in the report |
| 5 | 11 | **M4 (demo):** Asian Parent Mode report with the cousin, Nudge and Peek |

**Contract-first rule:** a WP that produces an HTTP API freezes it in its **Task 1** (routes, request and response models, exported OpenAPI file, handlers may return `501`). Consumers start from that file and the generated client; they don't wait for the implementation.

---

## Not in this plan (Later, spec §13.1)

Planned after the M4 demo works, as new WPs: repeating assignments; file hand-in, PDF rendering and the reuse check; the tier-2 desk detector and the phone parking zone (`GET/PUT /api/camera/zones`, C-18), only if WP02a shows headroom; live view over MQTT/WSS; weekly reports (P-09), comfort proposals, self-time sharing and self-time checks (`self_checks`, `self_buzzer`); Solo mode (P-13); guardian notifications; posture recalibration requests (D21, `calibrate_posture`); several guardians per household; distillation. Desk conditions (P-11) and Desk health (P-12) are also Later; their data already arrives through WP06 ingest.

## Global Constraints

Every task includes these. Values are copied from the spec and `CLAUDE.md`.

- Posture labels are fixed: `GOOD`, `SLOUCH`, `LEAN_FORWARD`, `LEAN_LEFT_RIGHT`, `NO_PERSON`, `UNKNOWN`. Low-confidence or stale vision never produces a posture warning. Missing data is never treated as 0; the UI shows "No reading".
- The edge owns every real-time decision. The cloud never sends "beep because of X"; it sends Shadows (settings, assignments) and `cmd` (human actions with `cmd_id` and `expires_at`).
- FocusGuard reaches the chair only through `chair_mqtt.ChairClient`. Only the chair bridge owns the gateway UART. No ESP32 code, no `raspberry_pi/` gateway, no Node A, PIR, pressure, lux sensor, lamp, fan, distance sensor or `/api/actuators`.
- Images: full frames, landmarks, keypoints and audio stay on the Pi, except (1) desk crops for tier 3 (RAM only, never stored, request logging off), (2) hand-in photos/files and (3) opt-in evidence photos (assignments only, Pi copy deleted after upload, S3 30-day TTL). Never take evidence photos in self time.
- Missing evidence is `unverified` with a reason, never "on task". `SCREEN_WORK` is never counted as verified.
- Demo/simulator mode is development-only (`PARENTSENSE_DEV=1` on the Pi, `dev` cloud stage). Production ingest rejects `source=simulator` for assignment data.
- Times are stored in UTC and shown in the household timezone (default `Asia/Bangkok`). Durations use the monotonic clock. Auto-start and `due_by` enforcement run only while the Pi clock is synced.
- No hand-written API clients or hand-written response types for any HTTP API (spec §9.7). Streaming and binary routes are the listed exceptions.
- Backend: pyright strict, 0 errors. Tests are `unittest` under `tests/` (backend) or `contracts/tests/`, `cloud/tests/`; run with `uv run ... python -m unittest`. Frontend: vitest; `typecheck`, `lint`, `test` must pass.
- Cloud: one personal AWS account on the Free Tier credits; Terraform in `cloud/infra/`; every resource tagged `project = "parentsense"`; region from `var.region` (default `us-east-1`, change only if Bedrock model access allows).
- UI copy: plain, sentence case, verbs on buttons; no eyebrows or kickers above headings; no emoji or Unicode glyphs as icons (`lucide-react`); errors are toasts, lasting conditions are inline notices; light and dark themes from tokens. The Console wording stays calm in both personas (flows D28).
- Simulated or illustrative values are labelled as such. Never state hardware results that weren't measured.

## Frozen interfaces

Changing any of these needs a PR against this file and `contracts/` first.

**Python package** `parentsense-contracts` (folder `contracts/`, import `parentsense_contracts`), produced by WP00. Modules and their public names:

| Module | Public names |
|---|---|
| `assignment` | `AssignmentState`, `AssignmentKind`, `WorkType`, `HandinMethod`, `Assignment`, `TRANSITIONS`, `TERMINAL_STATES`, `can_transition()`, `LATE_WINDOW` |
| `ledger` | `LedgerCategory`, `UnverifiedReason`, `LedgerRun`, `LedgerTotals`, `ConditionsSummary`, `WindowSummary` |
| `activity` | `ActivityLabel`, `CheckTrigger`, `Verdict`, `ACTIVITY_CATEGORY` |
| `family` | `SpotChecks`, `SPOT_CHECK_MEAN_SECONDS`, `ReportPersona`, `AgeProfile`, `EvidencePhotoRules`, `FamilyRules`, `default_rules()`, `apply_persona()`, `is_custom()` |
| `mqtt` | `Envelope`, `Source`, topic builders `device_topic()`, `live_topic()`, payload models `ChairMessage`, `EnvironmentMessage`, `PostureMessage`, `ActivityMessage`, `AssignmentMessage`, `SessionMessage`, `HealthMessage`, `HandinResultMessage` |
| `shadow` | `SettingsDesired`, `SettingsReported`, `PairingReport`, `AssignmentItem`, `Decision`, `AssignmentsDesired`, `AssignmentsReported`, `assignments_shadow_fits()` |
| `cmd` | `CommandKind`, `Command`, `AckStatus`, `CommandAck` |
| `handin` | `HandinVerdict`, `Completion` |
| `evidence` | `EvidenceKind`, `EvidencePhoto` |

**OpenAPI files** (committed, regenerated in CI):

| File | Produced by | Consumed by |
|---|---|---|
| `frontend/openapi.json` | WP01 (Pi backend, all `/api/...` routes), extended by WP03, WP09, WP10 | Console generated client `frontend/src/client/` |
| `cloud/openapi/portal.json` | WP06 Task 1 | Portal generated client `portal/src/client/` |
| `cloud/openapi/device.json` | WP06 Task 1 | Edge generated client `backend/parentsense/cloud/device_client/` |

**Edge settings** (`backend/.env`, read by `backend/config.py`):

| Variable | Meaning | Default |
|---|---|---|
| `PARENTSENSE_ENABLED` | Turn on assignments, lock and the local ParentSense API | `false` |
| `PARENTSENSE_DEV` | Development build: simulator may feed assignments | `false` |
| `PARENTSENSE_ASSIGNMENTS_FIXTURE` | JSON file of `Assignment` objects loaded at start (M1, before the cloud) | unset |
| `PARENTSENSE_ASSUME_CLOCK_SYNCED` | Treat the clock as synced (laptops, tests) | `false` |
| `PARENTSENSE_CLOUD_ENABLED` | Start the cloud bridge | `false` |
| `PARENTSENSE_THING_NAME` | IoT Thing name, e.g. `desk001` | unset |
| `PARENTSENSE_IOT_ENDPOINT` | IoT data endpoint (Terraform output `iot_endpoint`) | unset |
| `PARENTSENSE_CREDENTIALS_ENDPOINT` | IoT credentials provider endpoint (output `iot_credentials_endpoint`) | unset |
| `PARENTSENSE_ROLE_ALIAS` | Role alias for device HTTPS (output `iot_role_alias`) | unset |
| `PARENTSENSE_DEVICE_API_URL` | Device API base URL (output `device_api_url`) | unset |
| `PARENTSENSE_CERT_DIR` | Folder with `certificate.pem.crt`, `private.pem.key`, `AmazonRootCA1.pem` | `/etc/parentsense` |

**Terraform outputs** (WP05, names fixed): `iot_endpoint`, `iot_credentials_endpoint`, `iot_role_alias`, `device_api_url`, `portal_api_url`, `portal_url`, `cognito_user_pool_id`, `cognito_client_id`, `media_bucket`, `influx_url`, `influx_token_parameter`, `table_names` (map).

**DynamoDB tables** (WP05 creates, WP06 uses; `pk`/`sk` are strings):

| Table | Keys | Notes |
|---|---|---|
| `households` | `pk = household_id` | name, timezone |
| `memberships` | `pk = user_id`, `sk = household_id` | role `guardian` |
| `students` | `pk = household_id`, `sk = student_id` | display name, grade, `age_profile` |
| `devices` | `pk = thing_id`; GSI `by_household` on `household_id` | student_id, last_seen, health, family rules copy |
| `pairing_codes` | `pk = code_hash`; TTL `expires_at` | thing_id |
| `assignments` | `pk = thing_id`, `sk = assignment_id`; GSI `by_id` on `assignment_id` | full `Assignment`, state, sync status |
| `windows` | `pk = assignment_id`, `sk = attempt` (zero-padded) | `WindowSummary` |
| `timeline` | `pk = assignment_id#attempt`, `sk = ts#event_id` | activity verdicts, episodes, transitions |
| `handins` | `pk = handin_id`; GSI `by_assignment` | `HandinVerdict`, files, decision |
| `evidence` | `pk = assignment_id`, `sk = evidence_id` | `EvidencePhoto`, dispute |
| `reports` | `pk = assignment_id`, `sk = attempt` | narrative, persona |
| `commands` | `pk = cmd_id`; TTL | status |
| `ingest_dedupe` | `pk = event_id`; TTL 7 days | |
| `audit` | `pk = household_id`, `sk = ts#id` | |

**MQTT topics and Shadows:** exactly spec §9.1 and §9.3, built only through `parentsense_contracts.mqtt.device_topic()` and the Shadow names `settings` and `assignments`.

## Review Focus

Inputs the spec implies but no single test obviously covers; each line names the WP whose tests pin it.

1. **The Pi clock jumps** (NTP sync arrives minutes after boot, mid-assignment): durations stay correct (monotonic), auto-start waits for sync, times recorded before sync carry `clock_unsynced`. Pinned in WP03 Task 3.
2. **The backend restarts mid-assignment** (power cut, crash, deploy): the ledger writes one `offline` run from the last checkpoint, resumes the same attempt, and never double-counts seconds. Pinned in WP03 Task 4.
3. **The outbox replays late, duplicated or out of order** after a long offline period: ingest accepts each message once (by `event_id`) and judges it by its own `ts`, never by arrival order. Pinned in WP06 Task 5 and WP07 Task 1.
4. **A Shadow change arrives while an assignment is running** (cancel, edit of `due_by`, Redo for an offline desk): cancel moves it to `CANCELLED` and closes the window; edits never change a running attempt's start; decisions for an unknown id are ignored and reported. Pinned in WP07 Task 4.
5. **Two Console tabs act at once** (two "Start" or two "Hand in" taps): the second gets `409`, state changes once, the ledger has one window. Pinned in WP03 Task 7 and WP10 Task 2.
