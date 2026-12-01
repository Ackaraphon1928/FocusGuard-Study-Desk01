# ParentSense architecture

This document explains every part of the system, what each part talks to, and how a few typical moments move through it. What the project is, and why each feature exists, is in the [README](../README.md).

> **Built or proposed?** The desk side (Smart Chair, the Raspberry Pi program and the Student Console) is **built** and runs on real hardware. The ParentSense additions (assignments, the activity checks, evidence photos, the AWS cloud and the Guardian Portal) are **proposed**: designed in [`Asian_Parent_V3_IDEA.md`](Asian_Parent_V3_IDEA.md) and [`ParentSense_User_Flows.md`](ParentSense_User_Flows.md), not yet written. Nothing about radio reliability, inference speed, sensor accuracy or latency has been measured.

## 1. The big picture

```mermaid
flowchart LR
  subgraph Chair["Smart Chair (built)"]
    C3["ESP32-C3<br/>seat switch + MPU6050"] -->|"encrypted ESP-NOW"| S3["ESP32-S3<br/>gateway"]
  end
  subgraph Pi["Raspberry Pi: the edge (built)"]
    BR["Chair bridge<br/>chair_mqtt.service"] -->|"MQTT 5, local"| MQ["Mosquitto"]
    MQ --> BE["Edge program<br/>FastAPI backend"]
    HW["DHT11, I2S mic,<br/>camera + pan servo, buzzer"] <--> BE
    BE --> DB[("SQLite")]
  end
  S3 -->|"UART JSON"| BR
  BE <-->|"HTTP + polling, LAN"| CON["Student Console<br/>React, on the desk"]
  BE <-.->|"MQTT/TLS + HTTPS<br/>(proposed)"| AWS["AWS cloud<br/>(proposed)"]
  AWS <-.->|"REST + live MQTT/WSS<br/>(proposed)"| POR["Guardian Portal<br/>React, on the parent's phone<br/>(proposed)"]
```

Three places, three jobs:

| Place | Job | Works without the internet? |
|---|---|---|
| **The desk** (chair + Pi + Console) | Senses, decides and reacts in real time. Owns sessions, warnings, the buzzer and, later, assignments and verdicts | Yes, fully |
| **The cloud** (AWS) | Accounts and households, history, hand-in checking, AI reports, and relaying the guardian's actions | — |
| **The guardian's phone** (Portal) | Assign work, follow along, read reports, set family rules | Needs the cloud |

The one rule that shapes everything: **the edge owns every real-time decision.** The cloud never says "beep now"; it sends settings, assignments and explicit human actions (a nudge, a Peek), and the desk decides what to do with them.

## 2. Built vs proposed at a glance

| Component | Status | Lives in |
|---|---|---|
| Smart Chair firmware (C3 sensor, S3 gateway) | Built | `chair/` repo |
| Chair bridge service + `chair_mqtt` library | Built | `chair/` repo, runs on the Pi |
| Edge program: hardware layer, vision, engine, rules, sessions, storage, API | Built | `backend/` |
| Student Console (Home, My desk, History, Desk & sensors, Settings, Admin) | Built | `frontend/` |
| Optional local stack: Mosquitto, InfluxDB (historical monitoring is in the Console's My history page) | Built | `infrastructure/` |
| Optional AI session summaries (Gemini, aggregates only) | Built | `backend/` |
| Assignments, evidence ledger, window lock | Proposed | `backend/` (new modules) |
| Activity checks (tier 1–3), Peek, Nudge | Proposed | `backend/` + cloud |
| Evidence photos, hand-in | Proposed | `backend/` + cloud |
| Cloud (AWS IoT Core, Lambdas, DynamoDB, S3, Cognito, Google Cloud Gemini) | Proposed | `cloud/` (new) |
| Guardian Portal | Proposed | `frontend/` (second build target) |

## 3. Components

### 3.1 Smart Chair (built, `chair/` repo)

The chair answers two questions: **is someone sitting?** and **are they moving?**

| Part | What it does | Talks to |
|---|---|---|
| **ESP32-C3 sensor** (under the seat, 21700 battery) | Reads a seat contact switch (GPIO5) and an MPU6050 IMU at 25 Hz. Stays awake while occupied; deep-sleeps while empty and wakes on the seat switch or a heartbeat timer (~900 s). Stores reliable events before sending and retries until they're acknowledged | The S3 gateway, over **encrypted ESP-NOW** |
| **ESP32-S3 gateway** (by the Pi) | Receives ESP-NOW packets and passes them to the Pi as JSON lines | The Pi, over **UART** (S3 GPIO17/18 ↔ Pi GPIO14/15) |
| **Chair bridge** (`python -m chair_mqtt.service`, systemd on the Pi) | The **only** program allowed to open the UART. Stores every fact in its own SQLite outbox, acknowledges the chair, and publishes on MQTT 5 when the broker is up | Local Mosquitto, topics `smartchair/v1/...` |
| **`ChairClient`** (Python library, `chair-mqtt` 1.2.0 wheel) | Subscribes to the bridge's topics and calls typed async callbacks: `on_event`, `on_state`, `on_movement`, `on_bridge_status` | Used inside the edge program by `backend/chair.py` |

What the chair sends: occupancy edges and state syncs (event-driven, so silence while empty is normal), heartbeats, and movement batches **only while occupied and moving** (raw counts: 16384 per g, 131 per °/s). The chair has no clock, so events are ordered by `(boot_id, seq)` and timed by the Pi's `received_at_ms`.

### 3.2 The edge program (built, `backend/`)

One Python process on the Pi (FastAPI + uvicorn). It is the only owner of the camera and GPIO, and the single place where decisions are made.

| Part | File(s) | What it does | Talks to |
|---|---|---|---|
| **Hardware layer** | `backend/hardware/`, `backend/hardware_runtime.py` | Builds the parts for `HARDWARE_PROFILE=pi\|laptop\|none`: DHT11 temperature/humidity (BCM4), I2S microphone level in dBFS (relative, ≤ 0), buzzer (BCM24), continuous-rotation pan servo (hardware PWM, BCM13). Sensors run as background workers | Engine (as sources `pi_environment`, `pi_audio`), buzzer sink, pan tracker |
| **Vision service** | `backend/vision/service.py`, `posture.py`, `tracker.py` | Captures frames (Picamera2 on the Pi, OpenCV on a laptop), runs MediaPipe pose landmarks, calibrates, and classifies posture into six labels: `GOOD`, `SLOUCH`, `LEAN_FORWARD`, `LEAN_LEFT_RIGHT`, `NO_PERSON`, `UNKNOWN`. Drives the pan tracker. Keeps frames in memory only; an opt-in local MJPEG preview exists for setup | Engine (source `vision`), servo, Console (status + preview) |
| **Chair adapter** | `backend/chair.py` | Turns `ChairClient` callbacks into engine inputs: occupancy, gyro and dynamic-acceleration RMS, motion episodes, battery and link status. Never raises from a handler | Engine (internal chair sources) |
| **Engine** | `backend/engine.py`, `backend/core/` | The brain. Every tick: freshness of each source, presence (chair first, confident camera person as fallback), session state (`ACTIVE`, `PAUSED`, `BREAK`), the study-conditions score, warning rules, buzzer, samples. Deterministic: it never reads the clock itself | Everything above, storage, outputs |
| **Rules** | `backend/rules.py` | Sustained-condition warnings with cooldowns: slouch (beeps), lean (silent), noise (beeps), warm room, humidity (silent), movement break and eye break (break beeps) | Engine → events |
| **Storage** | `backend/storage.py` (SQLite in `backend/data/`) | Settings, sessions, events, one sample per second. Never images, audio or landmarks | Engine, API |
| **Outputs** | `backend/core/outputs.py` | Event sinks: buzzer pulses (two short beeps for beeping warnings, hardware mode only), outbound MQTT `focusguard/system/event`, optional InfluxDB mirror | Buzzer, Mosquitto, InfluxDB |
| **API** | `backend/main.py`, [`backend/API.md`](../backend/API.md) | REST under `/api` (state, history, sessions, events, settings, control, vision, export), the `/api/live` WebSocket, and the built Console as static files | Student Console |
| **AI summaries (optional)** | `backend/` summary code | With consent and credentials, sends **aggregate session numbers only** to Google Cloud Gemini for a written summary; otherwise a local template | Gemini |

Modes: **hardware** (real sensors) and **demo** (simulator, development only). Data is always tagged with its mode, and simulated values are labelled "Simulated data" in the Console.

### 3.3 Student Console (built, `frontend/`)

React 19 + TypeScript, served by the edge program on the home Wi-Fi (default `http://<pi>:8000`). It polls `/api/state` every second and works offline. The student has no cloud account; the Console *is* their identity.

| Screen | Shows |
|---|---|
| **Home** | "Hi. This time is yours.", current session, upcoming assignments (an empty state until pairing exists) |
| **My desk** | Session timer and controls, posture, Smart Chair (sitting time, still / moving, battery), room (temperature, humidity, noise, light estimate), study conditions score, recent reminders |
| **History** | Last hour / Today / 7 days charts and the session journal, each session with its own summary page; CSV export |
| **Desk & sensors** | One row per part with its status, error and fix hint |
| **Settings / Admin** | Reminder thresholds, sound, theme; Admin holds sensor timing, score weights and **Camera setup** (start/stop, view, calibrate, automatic local preview while you're on that page) |

Rules it follows: missing data reads "No reading", never 0; errors are toasts; reminders are cards; light and dark themes; demo tools exist only in development builds.

### 3.4 ParentSense on the edge (proposed)

New modules in the same edge program, so all real-time decisions stay on the desk:

| Part | What it will do |
|---|---|
| **AssignmentManager** | Holds the guardian's assignments (from a Device Shadow), opens and closes their time windows even offline, and runs the states `SCHEDULED → ACTIVE ⇄ PAUSED → HANDIN_PENDING → SUBMITTED → ACCEPTED`, plus `FINISHED`, `OVERDUE`, `CANCELLED` |
| **EvidenceLedger** | Puts every second of an assignment into one bucket: on task, screen, off task, break, unverified (with a reason), paused or offline. This is what the report is made of |
| **Window lock** | During an assignment, blocks the tricks: no demo mode, no engine-setting changes; attempts are recorded |
| **ActivityTrigger + tiers** | Decides when to check what the student is doing. Tier 1: posture model on the Pi. Tier 2: an on-device object detector on a desk-area crop (phone, book, laptop). Tier 3: when unsure and allowed, the crop goes to a cloud vision model. Random spot checks keep it unpredictable |
| **Evidence photos** | If the family turned them on, saves a camera photo when an off-task episode or posture warning is confirmed; shows it to the student with "That's not right" |
| **Sharing filter + outbox** | Decides what may leave the desk (assignment data always; self-time data only if the student shares it) and queues it durably on disk until the cloud confirms |
| **cloud_bridge** | One MQTT/TLS connection to AWS IoT Core with the desk's own X.509 certificate |

### 3.5 Cloud (proposed, AWS)

| Part | What it does |
|---|---|
| **AWS IoT Core** | The desk's door to the cloud: MQTT over TLS, one Thing and certificate per desk, least-privilege policy |
| **Device Shadows** `settings`, `assignments` | Desired/reported documents for family rules and assignments; they wait for an offline desk |
| **`cmd` topic** | Human actions with a time-to-live: `nudge`, `capture_now` (Peek), `calibrate_posture`; the desk answers on `cmd/ack` |
| **IoT Rules → ingest Lambda** | Validates every message (schema, registered desk, inside the assignment's time range), writes it to storage, and republishes live values for the Portal |
| **DynamoDB** | Households, members, students, desks, assignments, ledgers, hand-ins, evidence metadata, reports, commands, audit |
| **Time-series DB** | InfluxDB v2 on one small EC2 instance, written by the ingest Lambda over HTTPS, for charts; stopped between demos |
| **S3** | Hand-in photos/files and evidence photos, 30-day lifecycle; uploaded by the desk with presigned URLs |
| **vision-check Lambda** | Tier-3 activity checks: desk crop → Gemini vision model → strict JSON verdict; stores nothing |
| **hand-in Lambda** | Checks submitted work with Gemini (matches subject? how complete?) and publishes the result to the desk |
| **report Lambda** | Writes the narrative in the household's persona (Supportive or Asian Parent Mode, with the fictional cousin) from numbers computed deterministically |
| **Cognito** | Guardian sign-in, and browser credentials scoped to the household's live topics |
| **Portal API** | One Python FastAPI app on Lambda, behind API Gateway and the Cognito authorizer; checks household → desk on every call. Its OpenAPI document generates the Portal's client |
| **Hosting, logs** | S3 + CloudFront for the Portal; CloudWatch without payload bodies |

### 3.6 Guardian Portal (proposed)

A phone-first static React app in its own folder, `portal/`, separate from the Console (they share design tokens only), calling the Portal API through a generated client. Home (desk card, today's assignments), Assignments, a live view during an assignment (with Peek and Nudge), reports with the evidence ledger, hand-in and evidence photos, the weekly report with the fictional cousin, Family rules (persona, photos, checks, buzzer) and desk health.

### 3.7 Personas

Every guardian-facing text comes in **Supportive** or **Asian Parent Mode**. Choosing Asian Parent Mode applies a preset once: evidence photos on, random checks twice as often, the buzzer for phone use, Asian Parent nudges ("Your cousin is still studying.") and a fictional cousin in reports whose numbers are always a bit better than the student's real ones. The Student Console keeps the same calm wording in both modes.

## 4. How the parts talk

| From → to | How | Carries |
|---|---|---|
| Chair C3 → S3 gateway | ESP-NOW, encrypted, acknowledged | Occupancy, heartbeats, movement batches |
| S3 gateway → chair bridge | UART JSON, 1 owner | Same facts, plus gateway status |
| Chair bridge → edge program | MQTT 5 on local Mosquitto, via `ChairClient` only | Typed events and states |
| Pi sensors, camera → edge program | In-process (threads) | Readings, frames → posture labels |
| Edge program → buzzer, servo | GPIO / hardware PWM, in-process | Beeps, pan pulses |
| Edge program ↔ Console | HTTP REST + 1 s polling, `/api/live` WebSocket | State, history, settings, controls |
| Edge program → Mosquitto | MQTT | `focusguard/system/event` (hardware mode) |
| Edge program ↔ AWS IoT Core *(proposed)* | MQTT/TLS, X.509 | Topics `parentsense/v1/{thingId}/chair\|environment\|posture\|activity\|assignment\|session\|health`; Shadows; `cmd` / `cmd/ack`; `handin/result` |
| Edge program → API Gateway *(proposed)* | HTTPS, SigV4 | Vision checks, hand-in and evidence uploads (presigned S3) |
| Portal ↔ cloud *(proposed)* | REST (Cognito JWT) + MQTT over WSS (read-only) | Assignments, reports, rules, commands; live values |

## 5. Interactions, step by step

### 5.1 The student sits down (built)

```mermaid
sequenceDiagram
  participant Ch as Chair (C3 → S3)
  participant Br as Chair bridge
  participant En as Engine
  participant Co as Console
  Ch->>Br: seat contact closed (UART JSON)
  Br->>Br: store in SQLite outbox, ack the chair
  Br->>En: MQTT 5 → ChairClient.on_event
  En->>En: presence = true → auto-start session (ACTIVE)
  Co->>En: GET /api/state (every second)
  En-->>Co: session ACTIVE, sitting 0:00
```

If the chair isn't reporting, a confident camera person counts as presence instead. When the student leaves, the session pauses after `occupancy_pause_seconds` (15 s) and ends after `occupancy_end_minutes` (15 min).

### 5.2 The student slouches (built)

1. The camera frame goes through MediaPipe; the classifier says `SLOUCH` with enough confidence.
2. The rule engine sees `SLOUCH` held for `posture_warning_seconds` (30 s by default) and fires `POSTURE_WARNING`.
3. The output bus stores the event, beeps the buzzer twice (hardware mode), and the Console shows a reminder card: "Sit back a little".
4. A cooldown stops it repeating every second. `UNKNOWN` or stale posture never fires a warning, and nothing fires while the camera is turning.

### 5.3 The camera follows the student (built)

The vision service finds the person's horizontal offset; the pan tracker turns the continuous-rotation servo in short pulses until the person is centred. While it turns, posture is `UNKNOWN` and the light estimate is hidden, so motion blur never becomes a warning.

### 5.4 A guardian assigns homework (proposed)

```mermaid
sequenceDiagram
  participant G as Guardian (Portal)
  participant A as Portal API
  participant I as IoT Core (Shadow)
  participant E as Edge
  participant S as Student (Console)
  G->>A: POST /v1/assignments
  A->>I: update "assignments" Shadow (desired)
  I-->>E: delta (now, or when the desk is back online)
  E->>I: reported state SCHEDULED
  E->>S: shows in "Up next"
  S->>E: Start
  E->>E: ACTIVE, window lock on, ledger starts
  E->>I: assignment topic (via outbox)
```

### 5.5 Is the student on task? (proposed)

1. A trigger fires: a random spot check, a posture/motion change, or a guardian **Peek**.
2. **Tier 1** (posture) and **tier 2** (on-device detector on a desk-area crop) try to decide: phone in hand → off task; pen on paper → on task; a laptop → screen.
3. If tier 2 is unsure and `ai_images` is on, **tier 3** sends the crop to the vision-check Lambda → Gemini, which returns a verdict. Nothing is stored.
4. The verdict lands in the evidence ledger. Two agreeing off-task checks confirm an episode; with `enforcement_buzzer` on, the desk beeps three times.
5. If evidence photos are on, the desk saves a photo, shows it to the student, and queues it for upload.

### 5.6 Hand-in and report (proposed)

1. The student taps **Hand in** and photographs the work at the desk (or uploads a file, or marks it done).
2. The desk uploads it to S3 with a presigned URL; an S3 event starts the hand-in Lambda, which asks Gemini how complete it looks and publishes the result back to the desk.
3. When the window closes, the desk publishes the window summary (ledger totals, environment, posture).
4. The report Lambda writes the narrative in the household's persona; the Portal shows the numbers from data (never from the AI's text), the timeline with evidence photos, the hand-in verdict and **Accept / Redo**.

### 5.7 Nudge and Peek (proposed)

The guardian taps **Nudge** ("Phone. Now. In the parking spot.") or **Peek** in the Portal. The API publishes a `cmd` with an expiry; the desk acts only during an assignment, plays a chirp and shows the message (Nudge) or runs a check and publishes the verdict (Peek), then answers on `cmd/ack` (`done`, `expired`, `not_in_assignment`, `rate_limited`, `rejected`). No live camera feed is ever sent.

### 5.8 The desk goes offline (proposed)

Everything keeps working at the desk. Messages wait in the outbox on disk and replay when the connection returns; the cloud accepts them by their own timestamps, so order doesn't matter. Minutes the desk wasn't running at all count as **offline** in the ledger.

## 6. Where data lives

| Data | Where | Kept |
|---|---|---|
| Readings, sessions, events, settings | Pi SQLite | Until deleted |
| Camera frames, pose landmarks, audio | Pi memory only | Never stored (except evidence photos below) |
| Chair facts | Chair bridge SQLite outbox | Until delivered |
| Assignments, ledgers, reports *(proposed)* | DynamoDB | Household lifetime |
| Charts history *(proposed)* | InfluxDB on EC2 | Retention policy |
| Hand-ins and evidence photos *(proposed)* | S3 | 30 days |
| Desk crops for AI checks *(proposed)* | Lambda memory | Never stored |

Evidence photos are full camera frames, saved only during assignments for the kinds the guardian turned on, and always shown to the student first. Full frames are a deliberate simplification for the demo; the spec (§8.3) lists how a real product would narrow them.

## 7. Ports, processes and topics on the Pi

| Process | Port / device | Notes |
|---|---|---|
| Edge program (uvicorn) | `:8000` HTTP (LAN) | Also serves the built Console |
| Chair bridge | `/dev/serial0` (UART) | systemd service, the only UART owner |
| Mosquitto | `:1883` (localhost) | Chair topics + `focusguard/system/event` |
| InfluxDB (optional) | `:8086` | Docker stack in `infrastructure/` |

## 8. Further reading

- Product spec: [`Asian_Parent_V3_IDEA.md`](Asian_Parent_V3_IDEA.md) · User flows: [`ParentSense_User_Flows.md`](ParentSense_User_Flows.md)
- API: [`backend/API.md`](../backend/API.md) · Hardware setup: [`HARDWARE.md`](HARDWARE.md) · Camera: [`PC_CAMERA.md`](PC_CAMERA.md) · Verification: [`VERIFICATION.md`](VERIFICATION.md)
- Chair: `chair/README.md` and `chair/docs/` (protocol, bridge service, MQTT library)

## 9. Deep dive: the decision engine (built)

The rest of this document is the detailed reference for the edge program's engine, for anyone changing it.

### 9.1 Engine components

`FocusGuardEngine` (`backend/engine.py`) is a façade. It owns the single `RLock`, the mode, the vision source and the simulator, and runs small components that hold no locks and never read the clock: the engine passes `now`, and components report back only through plain values and the `EventEmitter`.

- `SourceRegistry` (`backend/core/sources.py`): validated ingest, per-source freshness and the merged sensor snapshot.
- `fuse_presence` and `PresenceTracker` (`backend/core/presence.py`): chair over camera, and the occupancy label and absence timing.
- `SessionTracker` (`backend/core/session.py`): session lifecycle, state machine, accounting, micro-session `reportable` flagging (`>= 60 s`), automatic away-break accounting, and persistence.
- `session_summary` (`backend/session_summary.py`): deterministic time-weighted session aggregation (energy-averaged dBFS noise, hysteresis noise spikes, posture ratios & entropy, motion episodes/RMS/coverage, sensor disagreement ratio, and the 4-part Study Condition Index).
- `RuleEngine` (`backend/rules.py`): the declarative warning rules with debounce and cooldown; durations are typed by `DurationSetting` / `rule_duration`.
- The scorer is the `study_score` function (`backend/study_score.py`).
- `OutputBus` (`backend/core/outputs.py`): stored events, event sinks (MQTT, buzzer), sample listeners and the `BuzzerPulse`. Every sampled point goes to SQLite and then to each listener once; Influx is one of those listeners.

Each `step(now)` runs, in order:

1. Reject a clock that moved backwards.
2. Account the previous tick to the session (clamped to the observation horizon in hardware mode, PC camera input or the offline scenario) and, under the same conditions (hardware mode, PC camera input or the offline scenario), clear rule timers after a gap longer than `sensor_stale_seconds`.
3. Simulate the demo inputs (demo mode only).
4. Ingest injected telemetry (simulator and tests).
5. Build the sensor snapshot, which expires stale sources.
6. Fuse and update presence.
7. Auto-start a session when someone is present and `auto_session` is on (a session the user ended stays ended until they leave).
8. Let the session follow presence; the absence timeout ends it.
9. Emit vision online/offline events on an edge.
10. Score.
11. Evaluate the rules; each firing records a warning event, pulses the buzzer when flagged `beep` and bumps its session counter.
12. Set the buzzer flag.
13. Record a sample, at most once per second.
14. Persist the session.

`tests/test_engine_golden.py` replays a fixed script against `tests/fixtures/engine_golden.json` to pin this behaviour; regenerate the fixture (`python -m tests.engine_golden --write`) only for an intended behaviour change.

### 9.2 Study Condition Score v2

The score describes the conditions at an occupied desk on a 0–100 scale. Posture and noise have the largest default weights because they provide direct feedback when someone adjusts their seat or reduces a disturbance. Temperature and humidity have separate weights so each can explain the result and remain usable when the other is missing. These bands and weights are engineering defaults for the prototype.

| Input | Weight | Component out of 100 |
|---|---:|---|
| Camera posture | 35% | `GOOD` earns 100. `SLOUCH`, `LEAN_FORWARD`, and `LEAN_LEFT_RIGHT` each earn 35. They have equal deductions because the label alone does not give severity. `NO_PERSON`, `UNKNOWN`, and ambiguous or low-confidence results provide no posture evidence. |
| Noise | 30% | At or below 45 dB earns 100. It drops linearly to 0 at 75 dB. A noise reading is required for this component. These bands are written for dB SPL; the hardware microphone reports uncalibrated dBFS, so the hardware bands still need re-baselining against the room (pending). |
| Temperature (°C) | 20% | 23–27 °C earns 100. It drops linearly outside that range to 0 at 13 °C and at 37 °C. |
| Humidity (% RH) | 15% | 40–60% RH earns 100. It drops linearly outside that range to 0 at 10% and at 90% RH. |

- **Occupancy decides when to score.** A current `occupied=1` OR active camera-fallback presence (`occupied=null` with fused `present=true` from a confident, unambiguous single camera person) allows scoring. `0` shows an empty desk (`EMPTY`). `occupied=null` with `present=false` shows `UNAVAILABLE`. Occupancy has its own timeline so time away stays visible without dragging down the score.
- **Coverage decides how much evidence is available.** Coverage is the percentage of configured weight with current usable observations. With at least 50% coverage, divide the sum of weighted component scores by the sum of the available weights. A noise reading of 60 dB with all other components ideal gives `0.30 × 50 + 0.70 × 100 = 85`. If the camera is unavailable and the other three components are ideal, the result is 100 with 65% coverage. Below 50%, the score is unavailable. Display coverage alongside the result so missing data stays visible.
- **Chair IMU adds movement context.** Show x, y and z angular rates and the magnitude `√(x² + y² + z²)` in °/s, alongside gravity-mitigated dynamic acceleration (`accel_x`, `accel_y`, `accel_z` batch-mean-removed RMS and orientation-invariant `accel_dyn_g` in `g`) from the chair source only. The Smart Chair samples its MPU6050 only while occupied and reports raw accelerometer and gyroscope batches only while the chair is moving, so the adapter converts them (131 counts per °/s, 16384 counts per `g`); no movement exists while the seat is vacant. It carries no score weight or standalone alert; when chair IMU is healthy and 0 motion episodes occurred during the current continuous sitting run, static-sitting phrasing is folded into `BREAK_REMINDER`.
- **The Console gives live context and history.** My desk shows presence, the score and its four parts, posture, the Smart Chair card (sitting time, still / moving, battery) and room readings. My history charts time at the desk, good posture and temperature for Last hour / Today / 7 days. Time series preserve gaps, and the score version identifies the applicable formula. There is no distance sensor, no light sensor and no lamp; `lux_estimate` is a camera-based display-only estimate.

### 9.3 Boundaries and state

- **Modes:** observations, sessions and events carry their mode. Demo never sounds the buzzer, starts the Pi sensor readers or publishes system events. Mode switching ends the current session, stops its camera owner and clears readings.
- **Demo camera:** real Python camera posture replaces generated vision; chair, environment and the buzzer remain simulated. Simulated chair occupancy follows reliable camera presence. Stopped, uncalibrated, uncertain or stale camera data does not manufacture a healthy posture or an occupied desk. Simulation resumes only through explicit selection.
- **Capture ownership:** native capture directly started by the dashboard stops when that page is hidden or left. Merely observing a pre-existing headless camera does not give the browser ownership. PC camera mode temporarily releases native capture and owns an exclusive token-bound browser lease; off/disconnect restores the prior native running/idle profile and its separate numeric calibration. That restored pipeline becomes backend-managed and keeps running after navigation. Explicit global stop, simulation or workspace changes cancel the lease without restart. Hardware-only `VISION_AUTOSTART` supports continuous Pi operation without a dashboard.
- **Occupancy:** fresh chair occupancy controls current presence. Without it, presence comes from a confident camera person alone (there is no PIR). The Smart Chair is event-driven and deep-sleeps while vacant (silent up to its heartbeat interval, 900 s by default), so the adapter holds its last occupancy fact instead of applying `sensor_stale_seconds`. Temporary absence pauses after its grace interval, and prolonged absence ends the session.
- **Session timing:** sessions auto-start immediately (`0 s`) on fused presence when `auto_session` is enabled, while micro-sessions with `sitting_seconds < 60` are marked `reportable: false` so brief accidental sit-downs stay excluded from reportable/shared summaries without hiding live UI feedback. Active time, camera-fallback time (`camera_fallback_seconds`), continuous sitting, screen time, confirmed breaks (`confirmed_break_seconds`, combining manual breaks and automatic away-and-return pauses within `occupancy_end_minutes`, counting restorative breaks at `>= break_duration_seconds`), and silent sensor disagreement (`disagreement_seconds`) are tracked separately. When a session closes due to `absence_timeout`, the 15-min empty timeout tail is not counted in sitting or break durations and `window_end` snaps to `last_present_epoch`.
- **Warnings:** sustained observed conditions and per-rule cooldowns govern reminders. `POSTURE_WARNING` (`beeps=True`, `slouch_events`) fires only on sustained `SLOUCH`. `LEAN_WARNING` (`beeps=False`, `lean_warning_seconds`), `WARM_WARNING` (`beeps=False`, `> warm_warning_c` for `environment_warning_seconds`), and `HUMIDITY_WARNING` (`beeps=False`, `< 30%` or `> 70%` RH for `environment_warning_seconds`) emit silent hints without buzzing or counting slouches. `BREAK_REMINDER` folds in static-sitting context when the chair IMU is healthy and no motion episodes occurred in the current sitting run. Sensor disagreement is recorded silently in `disagreement_seconds` / quality metrics and never pops up an alert. Vision reliability gates posture alerts; camera failure does not disable independent environmental sensing.
- **Actuation:** the outputs are the bounded buzzer (two 0.12 s beeps for warning events flagged `beep`, hardware mode only) and the pan servo, which only tracks the person and is independent of rules; warnings require presence and fresh inputs. Both run in-process, so there is no command expiry, watchdog or acknowledgement; the software knows it played the beeps, not that they were audible.
- **Privacy:** No HTTP route accepts sensor metadata, and the JSON APIs reject image/audio/landmark payloads. The dedicated PC-camera WebSocket accepts same-origin, leased binary JPEG input only, capped at 512 KiB and 1280×960 before native decode. Browser capture is at most 640×480/10 FPS with one frame in flight. Python retains frames/points only in memory. Normal status JSON contains labels and derived geometry, with `landmarks: []`. Optional local MJPEG preview transmits images to the dashboard while enabled; no images are persisted, logged or sent to Gemini.
- **Debugging:** terminal INFO logs report camera lifecycle, actual delegate, calibration, posture transitions/reasons and rate-limited FPS/inference timings. DEBUG adds numerical derived geometry without media.
- **AI:** consent and configured credentials are required for cloud summaries. Only aggregate session statistics enter the prompt. Local fallback is labeled; model output never controls an actuator.

### 9.4 Raspberry Pi 5 and verification

The Python classifier and camera service can move from a PC to the supported 64-bit Pi environment without moving logic back into React. OpenCV handles USB cameras; Picamera2 handles a configured CSI/libcamera stack. CPU is the default inference delegate. A Pi 5 GPU does not guarantee compatibility with the installed MediaPipe GPU delegate; attempted GPU initialization falls back to CPU and reports what actually runs. Measure throughput on the assembled target hardware.

The extracted screenshot fixture and `python -m evaluation.evaluate_pc_posture` preserve reproducible classifier regression checks. Frozen-landmark replay, native MediaPipe re-extraction, live webcam behavior and physical sensor performance are separate forms of evidence. Passing one does not establish the others.

See [API reference](../backend/API.md), [Python camera setup](PC_CAMERA.md), [hardware deployment](HARDWARE.md), [verification record](VERIFICATION.md) and [evaluation protocol](../evaluation/README.md). Multi-desk identity, notifications, OTA updates and a trained advanced classifier remain extensions; cloud synchronization is the proposed ParentSense work in sections 3.5–3.7.
