# ParentSense v3 — Study-Window Verification Desk with a Tiered Edge→Cloud AI Cascade

> **Status:** design proposal for a course final project, not a description of built code. Every threshold, cadence, latency and cost below is an initial design target, not a measurement.
> **Date:** 30 November 2026 (rev. 2, after design review)
> **Supersedes:** v1 (`Asian_Parent_Monitoring_IDEA.md` in the project workspace root, outside this repo; v1.3: consent-first, aggregates only) and v2 (`Asian_Parent_V2_Cloud_AI_IDEA.md`: cloud VLM activity judge).
> **Base:** FocusGuard `master` (PR #4 merged: `session_summary.py`, SLOUCH-only buzzer, silent `LEAN_WARNING`) and Smart Chair `chair-mqtt` 1.2.0.
> **Hardware:** unchanged. Smart Chair (ESP32-C3 seat contact + MPU6050, ESP32-S3 gateway); Raspberry Pi with DHT11, I2S mic, CSI camera on a continuous-rotation pan servo, and a buzzer.

---

## 1. What v3 is

ParentSense is a study desk that answers a parent's question:

> **"Was the assigned study time spent on task, and, when there was work to hand in, was it done?"**

It does this without a camera feed, and it stays useful to the student outside assigned time.

**Framing.** ParentSense is a university IoT final project with a wink: a product for the stereotypical Asian parent who wants their child to succeed so badly that they want to control everything. **Asian Parent Mode** is the product's point and its demo; **Supportive** is the gentle alternative. The joke works because the data is real: every number in a report comes from the desk, and only the tone and the fictional cousin (§7.3) are exaggerated. The Student Console stays calm and kind in both modes.

### Users

| Role | Who | Relationship to the device |
|---|---|---|
| **Guardian** (primary, buyer, account owner) | Parent or caregiver | Creates assignments, sees reports, sets family rules |
| **Student** (daily user) | The child at the desk: **elementary (P1–P6, ~6–12 years) or lower secondary (M1–M3, ~12–15 years)** | Uses the Student Console, starts assignments, hands in work when asked, owns their time outside assignments |
| **Solo learner** (secondary) | A learner with no guardian on the account | Same device in solo mode. Creates their own assignments; reports stay private to them |

### Two kinds of assignment

Not every study session has something to hand in:

| Kind | Example | Ends when | Evidence |
|---|---|---|---|
| **Study block** | "Study 45 min tonight", "read for 30 min", revision | The student taps **Finish** (or `due_by` passes while active) | Verified-time ledger only |
| **Homework** | "Math worksheet 4.2" | The student **hands in** work | Ledger + hand-in check |

### What it measures, honestly

The device sees **behaviour at the desk and, for homework, the work handed in**. It does not measure learning. It reports:

1. **Process:** how many minutes of the assignment were *verified* on task, off task, on screen, away, or *unverified*, and why.
2. **Output (homework only):** whether the student handed in work that looks like the assigned subject, how complete it looks, and how strong that evidence is.

### Design principles

1. **Check the work when there is work.** A faked pose doesn't fake a filled-in page.
2. **Missing evidence is "unverified", never "studied".** Gaps count against verification, with a reason attached. This is the project rule "missing data is never treated as 0", applied to reports.
3. **Monitoring runs only inside assignments.** Outside them, the desk belongs to the student.
4. **Transparency, not a veto.** The student can pause sharing, but the guardian sees that it was paused. The student always sees what the guardian sees.
5. **Evidence is mostly text.** The guardian gets labelled, timestamped verdicts. Images are the hand-in photo or file and, when the family turns them on, evidence photos (§6.7).
6. **The desk can't be switched into a fake state during an assignment** (§3.3).
7. **Useful to the student too.** Outside assignments: posture coach, break reminders, their own stats.

### Personas

Reports and nudges come in two tones: **Supportive** (default) and **Asian Parent Mode** (playful, very high expectations). The persona sets the tone of every guardian-facing text. Choosing a persona also **applies a preset** of family rules once, which the guardian can then change rule by rule (§7.3). It never changes what the desk measures, its thresholds, or what the student can see.

### Out of scope

- **Identifying who is sitting.** One student per desk; a sibling at the desk is counted as the student.
- **Rewards** for verified work.
- **Grading correctness** of hand-ins.
- **Guardian notifications** are an optional extra (§7.5), not MVP.

---

## 2. Changes from v1 and v2

| Topic | v1 | v2 | v3 |
|---|---|---|---|
| Primary user | Student | Parent (implicit) | Guardian owns the account; student has transparency rights and their own time |
| When monitoring runs | Whenever the desk is occupied (aggregates only) | Whenever the desk is occupied | Only inside assignments; outside them, private use |
| Main evidence | Condition aggregates | Activity verdicts | Verified-time ledger + activity verdicts + hand-in check for homework |
| Gaps in data | Shown as coverage | Not addressed | Counted as **unverified**, listed with a reason |
| Tamper resistance | n/a | n/a | Window lock on the Pi during assignments |
| Activity inference | Forbidden | Cloud VLM on every trigger | Tier 2 on-device detector for the easy cases; cloud VLM for the rest |
| Images leaving the Pi | Never | Full frames on every trigger + periodic | The whole camera frame, head included, on tier-3 escalation (in memory only; §5.4); hand-in photos/files; opt-in evidence photos (§6.7) |
| Images stored in the cloud | None | Latest ~20 thumbnails | Hand-in photos/files and opt-in evidence photos (30-day TTL); tier-3 check images never |
| Who decides the buzzer | Edge | Cloud publishes `/cmd` | Edge, using the verdict returned to it |
| Activity labels | n/a | `PHONE_DISTRACTION`, `SLEEPING_ON_DESK`, … | Observable labels: `PHONE_IN_USE`, `HEAD_DOWN`, … plus `UNCLEAR` |
| Pi dashboard | Local only | Removed (headless) | Kept as the **Student Console**, with a local API (§9.5) |
| Posture model | MediaPipe | MediaPipe | Pluggable behind a perception contract (§5.0) |
| Cloud | IoT Core + Lambda + DynamoDB + Cognito | Single FastAPI VM or serverless | IoT Core + Shadows + Cognito + Lambda + time-series DB + DynamoDB + S3 |

---

## 3. Modes, assignment lifecycle and the window lock

### 3.1 Self time vs assignment

| | **Self time** (default) | **Assignment** (state `ACTIVE` or `PAUSED`) |
|---|---|---|
| Who owns the data | Student | Family rules (set by the guardian, always visible to the student) |
| What the guardian sees | Device online/offline, plus anything the student chooses to share (`self_sharing`, §9.3) | Live status, activity timeline, verified-time ledger, hand-in, report |
| Activity checks | Only if the student turns on `self_checks` (Comfort settings, off by default) | Trigger checks + random spot checks (§5.2) |
| Buzzer | The student's own reminders | Plus the enforcement alert, if the guardian enabled it (§5.6) |
| Nudge / Peek | Not available | Available, rate-limited, visible to the student |
| Window lock | Off | **On** (§3.3) |

In **solo mode** there is no guardian: the learner creates assignments, the window lock is optional, and reports are visible only to them.

### 3.2 Assignment states

One state enum is shared by the edge, the cloud and the UI:

| State | Meaning |
|---|---|
| `SCHEDULED` | Synced to the desk, not started. `seen_at` is set when the student opens it |
| `ACTIVE` | Running; the ledger classifies every second |
| `PAUSED` | The student paused sharing; local reminders continue, no checks run, the ledger records `PAUSED` |
| `HANDIN_PENDING` | Homework: the student pressed "Hand in"; the photo/file is uploading or being checked. The ledger has stopped |
| `SUBMITTED` | Homework: hand-in verdict recorded, waiting for the guardian |
| `ACCEPTED` | Homework: the guardian accepted it. Terminal |
| `FINISHED` | Study block: ended by the student or at `due_by`. Terminal |
| `OVERDUE` | `due_by` passed with no hand-in (homework), or the assignment never started (either kind). A late hand-in is still allowed if `allow_late` |
| `CANCELLED` | The guardian cancelled it. Terminal |

```mermaid
stateDiagram-v2
  [*] --> SCHEDULED: guardian creates (synced via Shadow)
  SCHEDULED --> ACTIVE: student Start, or auto-start on sit-down inside the window
  ACTIVE --> PAUSED: student pauses sharing
  PAUSED --> ACTIVE: student resumes
  ACTIVE --> HANDIN_PENDING: homework: Hand in
  PAUSED --> HANDIN_PENDING: homework: Hand in
  HANDIN_PENDING --> ACTIVE: upload cancelled by the student
  HANDIN_PENDING --> SUBMITTED: verdict received / mark_done recorded
  SUBMITTED --> ACCEPTED: guardian Accept
  SUBMITTED --> SCHEDULED: guardian Redo (new due_by)
  ACTIVE --> FINISHED: study block: Finish, or due_by
  PAUSED --> FINISHED: study block: due_by
  SCHEDULED --> OVERDUE: due_by, never started
  ACTIVE --> OVERDUE: homework: due_by, no hand-in
  PAUSED --> OVERDUE: homework: due_by, no hand-in
  OVERDUE --> HANDIN_PENDING: late hand-in (allow_late)
  SCHEDULED --> CANCELLED: guardian
  ACTIVE --> CANCELLED: guardian
  PAUSED --> CANCELLED: guardian
  OVERDUE --> CANCELLED: guardian
```

**Who decides each transition:**

- **The edge applies every transition** and reports it in the `assignments` Shadow (`reported.states`) and on the `assignment` topic. That includes the guardian-triggered ones (Accept, Redo, Cancel), which arrive as desired-state changes. The edge is the source of truth because it runs offline.
- **When the cloud sees `due_by` pass but the device is offline**, it shows "overdue (device offline)" provisionally. The edge's own report replaces this when it reconnects.
- **A failed hand-in** returns the assignment to `HANDIN_PENDING` with an error and a retry action (§6.4). It stays there until the student retries or cancels.

**Rules:**

- **At most one assignment is `ACTIVE` or `PAUSED` per desk.** Auto-start picks the `SCHEDULED` assignment with the earliest `due_by` inside its window. The student can choose a different one on the Console before starting.
- **Starting early:** "Start" works any time before `due_by`. Auto-start works only inside `[start_after, due_by]`.
- **Finishing a study block early** is allowed; the report shows "finished early (32 of 45 min)".
- **Redo** sets a new `due_by` (chosen by the guardian) and increments `redo_count`.
- **Clock:** auto-start and `due_by` enforcement run only after the Pi's clock is synced. Until then the student can still Start manually, and the window's timestamps are flagged `clock_unsynced`. Durations use the monotonic clock.

### 3.3 Window lock

While an assignment is `ACTIVE`, `PAUSED` or `HANDIN_PENDING`, the Pi backend locks everything that could fake or hide the evidence:

| Locked | How |
|---|---|
| Mode | Forced to `hardware`; `POST /api/mode` returns 423 (Locked) |
| Vision source | Forced to `hardware_camera`; `pc_camera` and `POST /api/vision/input` disabled |
| Live camera preview | `/api/vision/preview*` disabled (the only preview during a window is hand-in capture, §6.4) |
| Engine settings | `PATCH /api/settings` accepts only comfort fields (§8.2) |
| Family rules | Read-only on the Pi |
| Simulator data | The cloud's ingest rejects `source=simulator` for assignment data |

- Any rejected change is recorded in the ledger as a reason (`lock_violation`) and shown in the report.
- **Admin actions** (pairing, unlock for maintenance) need a **Console PIN** set by the guardian at pairing.
- **Demo mode is development-only and removed before release.**
  - A development build (`PARENTSENSE_DEV=1` on the Pi, plus the `dev` cloud stage) can let the simulator feed assignments, for testing and the course video. Everything is labelled `source=simulator` end to end, and the portal shows a "DEMO" banner.
  - Release builds ship without this switch: it isn't a family rule or Shadow field, so it can't be turned on remotely.
  - The production ingest always rejects `source=simulator` for assignments.

---

## 4. Architecture

```mermaid
flowchart TB
  subgraph Chair["Sensor node: Smart Chair"]
    SC["ESP32-C3: seat contact + I2C MPU6050"] -->|encrypted ESP-NOW| S3["ESP32-S3 gateway"]
  end

  subgraph Pi["Gateway: Raspberry Pi (single edge program + chair bridge)"]
    S3 -->|UART JSON| CB["chair_mqtt.service (owns UART)"]
    CB -->|"MQTT 5 smartchair/v1/* (library-internal)"| LM["Local Mosquitto"]
    LM --> CA["ChairAdapter (ChairClient callbacks only)"]
    HW["DHT11 + I2S mic"] --> ENG
    CAM["CSI camera + pan servo"] --> MP["Posture model (pluggable) + PanTracker (tier 1)"]
    MP --> ENG["FocusGuardEngine + RuleEngine"]
    CA --> ENG
    ASG["AssignmentManager + EvidenceLedger + WindowLock"] <--> ENG
    ENG --> TRG["ActivityTrigger (triggers + spot checks)"]
    TRG --> T2["Tier 2: on-device desk detector"]
    T2 -->|"confident"| ACT["ACTIVITY_SOURCE (engine internal)"]
    T2 -->|"unclear + ai_images"| VC["VisionClient (HTTPS, SigV4)"]
    VC --> ACT
    ACT --> ENG
    ENG --> BZ["BuzzerSink (beep patterns)"]
    ENG --> CF["Sharing filter + durable outbox"]
    ENG <--> SCN["Student Console (local React + local API, :8000)"]
    CF --> CBR["cloud_bridge (IoT Core MQTT/TLS, X.509)"]
  end

  subgraph AWS["Cloud (AWS)"]
    CBR <-->|"telemetry, shadows, cmd, handin result"| IOT["AWS IoT Core + Device Shadows"]
    VC -->|"frame + context"| VAPI["API GW (IAM) → vision-check Lambda"]
    VAPI <--> GEMINI["Google Cloud Gemini (image understanding)"]
    CBR -->|"hand-in: presigned PUT"| OBJ["S3 (hand-ins; 30-day TTL)"]
    OBJ -->|"object created"| HL["hand-in Lambda"]
    HL <--> BR
    HL --> IOT
    IOT --> RULE["IoT Rules → ingest Lambda (schema, registry, assignment time range)"]
    RULE --> TS["InfluxDB v2 on EC2"]
    RULE --> DDB["DynamoDB"]
    RULE --> LIVE["republish → parentsense/v1/live/{householdId}/{thingId}/…"]
    RPT["report Lambda"] <--> BR
    RPT <--> DDB
    API["Portal API (FastAPI on Lambda, API GW + Cognito authorizer)"] <--> DDB
    API <--> TS
    API --> OBJ
    API --> IOT
  end

  subgraph Web["Guardian Portal (cloud React)"]
    PP["Guardian Portal"] <-->|REST| API
    PP <-.->|"MQTT over WSS, subscribe-only, own household live topics"| LIVE
  end
```

### Ownership rules

- **The edge owns every real-time decision**: presence, assignment state, the evidence ledger, posture warnings, the final activity verdict and the buzzer.
  - The edge gets assignments from a named Shadow (§9.3), so they open, close and go overdue correctly while offline.
  - The cloud never sends "beep because of X". It sends settings and assignments (Shadows) and explicit human actions (`cmd`).
- **The cloud owns** identity, household authorization, history, hand-in storage and checking, reports, the vision model calls and the configuration workflow.
- **The chair stays behind `ChairClient`.** The edge republishes values derived by `ChairAdapter` on its own `parentsense/v1/...` topics. No Mosquitto bridge on `smartchair/v1/#`.
- **Two frontend apps.** `frontend/` is the Student Console (served by the Pi backend, reachable on the LAN at `http://<pi>.local:8000`, working offline). `portal/` is the Guardian Portal (a static app hosted in the cloud). They share design tokens, not code, so neither depends on the other.
- **No hand-written API clients.** Every HTTP API is FastAPI with typed responses, and every caller uses a client generated from that API's OpenAPI document (§9.7).

---

## 5. Perception and the activity cascade

### 5.0 Perception contract (model-agnostic)

The design does not depend on MediaPipe. MediaPipe Pose is today's backend implementation. It does poorly when the head is out of frame (an informal observation from `posture_lab/` experiments, not yet measured), and other models are being compared there. v3 extends `posture_lab`'s `Prediction(label, confidence, detail)` into a contract with what the engine and pan tracker actually need:

```python
class PostureModel(Protocol):
    name: str
    capabilities: frozenset[str]           # subset of {"person_box", "keypoints", "calibration"}
    def predict(self, frame: BGRImage) -> PosturePrediction: ...
    def close(self) -> None: ...

@dataclass(frozen=True)
class PosturePrediction:
    label: PostureLabel                     # one of the six fixed labels; UNKNOWN when unsure
    confidence: float
    person_detected: bool                   # feeds presence fusion (backend/core/presence.py)
    person_count: int                       # > 1 → ambiguous_people
    person_box: Box | None                  # pan tracking, person-in-view test for the check image
    keypoints: Mapping[str, Point] | None   # wrists/shoulders, if available
    calibrating: bool
    model: str                              # recorded with every posture sample
```

**Minimum for hardware mode:** `label`, `confidence`, `person_detected`, `person_count`. Features that need more degrade like this:

| Missing capability | Effect |
|---|---|
| `keypoints` | No T2 hands-up trigger; "phone in hand" in tier 2 uses the lower part of `person_box` instead of hand positions |
| `person_box` and `keypoints` | Pan tracking needs a separate lightweight person detector; without it a check is sent whenever the posture model reports a person |
| `calibration` | No personal calibration; labels come from the model alone |

Rules for any model:

- **Output must be one of the six fixed labels** (`GOOD`, `SLOUCH`, `LEAN_FORWARD`, `LEAN_LEFT_RIGHT`, `NO_PERSON`, `UNKNOWN`). A model that can't make a distinction must not guess between finer labels. How a coarse model's "bad" maps onto the set is an open decision (§15), since `SLOUCH` drives the buzzer.
- **Low confidence → `UNKNOWN`**, never a warning.
- **Swapping models is a configuration change.** Results are compared by E1 using the `model` field.
- **The pan tracker today is built on MediaPipe landmarks** (`backend/vision/pan_subject.py`, `backend/vision/subject.py`). Moving it onto this contract means adapting it to take a box or keypoints.
- **A cloud posture model** would need full frames continuously, so it is for experiments on development devices only, not the household default.

Tier 2 uses the same idea: any COCO-class detector (EfficientDet-Lite, a YOLO variant, …) behind `DeskDetector.predict(crop) -> list[Detection]`.

### 5.1 Tiers

| Tier | Where | Runs | Image leaves the Pi? | Resolves |
|---|---|---|---|---|
| **1. Body + context** | Pi: posture model, chair, mic | Continuously | No | Posture labels, tamper signals; *whether* to look closer |
| **2. Desk detector** | Pi: COCO-class detector | ~1 FPS while a check is open | No | Only the cases in §5.3: phone in hand, phone parked, screen in use |
| **3. Cloud VLM** | Gemini image understanding via the vision-check API | When tier 2 can't decide, within a daily budget | Yes: one whole frame (head included), processed in memory | Writing vs reading vs head down, paper vs screen, subject/material tags |

Tier-1 and tier-2 FPS, accuracy, and Pi CPU/temperature cost are **unmeasured**; benchmark them in `pi_hub/bench` before relying on them.

### 5.2 Checks

A check opens only when the **gates** hold: fused `present = true`, the pan tracker has settled, the assignment isn't `PAUSED`.

| Check | When (initial values) | Mode |
|---|---|---|
| T1 Ambiguous lean | `LEAN_FORWARD` sustained ≥ 8 s; cooldown 30 s | Assignment; self time if `self_checks` |
| T1 (phone hint) | The camera's tier-1 phone-in-hand signal holds over a full window of samples (§5.3: uncalibrated, so a hint, never a verdict); cooldown 120 s (unmeasured). A source of T1, not a new trigger: T2 stays the hands-up hold. `CheckScheduler.tick(..., phone_hint=…)`; the check goes to tier 3 | Assignment only, with a cloud client |
| T2 Hands-up hold | Both wrist keypoints raised and close together ≥ 5 s; cooldown 30 s (keypoint models only) | Assignment; self time if `self_checks` |
| T3 Restless + noisy | Chair motion episode overlapping `noise_dbfs` above the room baseline; cooldown 60 s | Assignment; self time if `self_checks` |
| **T4 Random spot check** | First check 5–15 s after start once the gate opens, then random interval (exponential; mean ~90 s for `spot_checks: normal`, ~45 s for `frequent`, capped at 110 s; none for `off`), **no minimum gap**, so a check that just happened says nothing about when the next one comes | Assignment only |
| T5 On demand | Student "Check now"; guardian "Peek" (§7.4) | As stated |
| T6 Confirmation | 20–30 s after a first off-task verdict (§5.6) | Assignment |

The cloud budget is capped separately (daily per device). Spot checks run tier 2 locally and escalate only when it can't decide.

**Phone hint.** Until tier-2 rules are calibrated (E2), the local phone-in-hand signal cannot decide a check (§5.3). It only opens a T1 check, and that check is decided by tier 3 like any other. No ledger entry, evidence photo (§6.7) or alert comes from the hint alone. Without a cloud client, or with today's budget used up, the check ends `UNCLEAR` with that reason.

### 5.3 What tier 2 may decide

Tier 2 only asserts what an object detector can actually support. Everything else escalates to tier 3 (or becomes `UNCLEAR` without `ai_images`/budget).

| Detection in the check image | Tier 2 result |
|---|---|
| `cell phone` overlapping the hand region (keypoints, else lower part of `person_box`) in ≥ 2 of 3 frames | `PHONE_IN_USE` |
| `cell phone` inside the **phone parking zone** | `phone_parked = true` (a flag on the verdict, not a label) |
| `laptop`, `keyboard` or `tv` (COCO's class for monitors), no phone in hand | `SCREEN_WORK` (safe because screen time is never counted as verified) |
| `book` or paper | **Never** `READING`/`WRITING`; escalate |
| No person in the image while presence is true | No label; ledger reason `no_person_seen` |
| Anything else | Escalate |

Tier-2 confidence is a rule-level score calibrated in E2, not the raw detection score.

**Phone parking zone:** a fixed rectangle in the camera's calibrated home view, set during desk setup. It's checked only while the camera is at its home position.

### 5.4 Check image (whole frame)

**Owner decision (2026-12-02), a deliberate privacy trade-off.** The check image is the **whole camera frame, head and face included**. The camera must face the student, because posture and pan tracking need the face. A below-the-shoulders crop therefore showed mostly torso, not the desk, and the cloud model answered `UNCLEAR` (about 0.2 confidence) almost every time. The head and gaze direction are strong evidence for the activity (looking down at paper, at a screen, at a phone), so the image now includes them.

- **Image:** the whole frame whenever the posture model sees a person; no person gives no image (ledger reason `no_person_seen`). No region crop.
- **Size:** long side at most 640 px, JPEG quality around 75 (one retry at 60 if over the target), target about 60 KB (a 640×360 frame is expected to be about 30–60 KB; not yet measured on the Pi).
- The image lives in RAM only and is discarded after the check. It is never written to disk, logged or stored, on the Pi or in the cloud. The student is still told about every check, and the prompt still asks for the activity only and never to identify the person.
- **Limitation:** the cloud AI sees the student's face and whatever else is in view (room, passers-by) for each tier-3 check. A higher or vertical camera mount might allow desk-only crops again later; until then this is an accepted limitation, listed with the evidence-photo one in §8.3.

### 5.5 Activity labels

| Label | Meaning | Ledger category (§6.3) |
|---|---|---|
| `WRITING` | Pen or pencil on paper, notebook or worksheet | On task |
| `READING` | Book or paper being read | On task |
| `SCREEN_WORK` | Laptop, monitor or keyboard in use | Screen (content not verified) |
| `PHONE_IN_USE` | Phone or tablet held or looked at (COCO has no tablet class, so tablets need tier 3) | Off task |
| `HEAD_DOWN` | Head resting on desk or arms ("asleep" is not claimed) | Off task |
| `OTHER` | Eating, toys, a game controller, drawing unrelated to the task | Off task |
| `UNCLEAR` | Abstained, unusable crop, below threshold, budget exhausted, or AI unavailable | Unverified (`unclear`, `budget_exhausted` or `ai_unavailable`) |

Activity is a separate channel; it never rewrites the six posture labels. For a `screen` assignment, `SCREEN_WORK` is the expected activity and the report presents it that way.

### 5.6 Verdicts on the edge

```
check opens (check_id, frame capture time t_capture)
  → tier 2 on 3 crops (≈3 s)
  → tier 2 may decide (§5.3)?  → verdict(tier=2)
  → else ai_images and budget left?  → POST vision-check → verdict(tier=3)
  → else  → verdict(UNCLEAR, reason)
verdict → engine.ingest_internal(ACTIVITY_SOURCE, fields, captured_at=t_capture, valid_until=t_capture + 120 s)
        → EvidenceLedger.record(verdict)
```

**`ACTIVITY_SOURCE` mechanics:**

- It is registered in `models.SOURCES` like `CHAIR_SOURCE`.
- It uses its own field names so that `snapshot()` doesn't overwrite vision fields: `activity`, `activity_confidence`, `activity_tier`, `activity_check_id`, `phone_parked`. `SensorSnapshot` is extended with them.
- Verdicts are ingested with the frame's capture time. A verdict older than the current one (e.g. a slow tier-3 reply after a newer tier-2 verdict) is dropped quietly, not raised.
- The engine clears it (`clear_internal`) when presence changes or the posture becomes `NO_PERSON` / `UNKNOWN`. Ordinary posture changes (`GOOD` ↔ `LEAN_FORWARD` while writing) don't clear it.

**Effects:**

| Verdict | Effect |
|---|---|
| `WRITING`, `READING` | On-task time. The silent `LEAN_WARNING` hint isn't shown while this verdict is fresh |
| `SCREEN_WORK` | Screen time; the eye-break reminder applies as today |
| `PHONE_IN_USE`, `HEAD_DOWN` | Off-task episode; schedules a T6 confirmation check; enforcement alert if confirmed |
| `OTHER` | Off task, logged. Never an alert |
| `UNCLEAR` | Unverified, logged. Never an alert |

**Enforcement alert** (the "Asian Parent buzzer") fires only when all of these hold:

1. An assignment is `ACTIVE` and the family rule `enforcement_buzzer` is on (always shown on the Student Console). In self time, only if the student turned on `self_buzzer`.
2. **Two consecutive checks** return the same off-task label (`PHONE_IN_USE` or `HEAD_DOWN`), **20–120 s apart**, with no different label in between. The second is usually the T6 confirmation check.
3. Each verdict passes its tier's threshold. Initial: 0.8 for tier 3's self-reported confidence; tier 2 rules as calibrated. Both are recalibrated from E2.
4. The alert cooldown (initial 5 min) has passed.

### 5.7 Buzzer patterns

Today the beep count comes from `BuzzerSink` (`backend/sinks.py`), which plays `Buzzer.beep` (≤ 5 beeps, `backend/hardware/actuators/buzzer.py`) for warning events with `beep=True`. `BuzzerPulse` (`backend/core/outputs.py`) is only the 1-second on-flag shown in state.

v3 adds a `beep_pattern` to the warning event, mapped in `BuzzerSink`:

| Pattern | Sound (initial) | Used for | Gated by |
|---|---|---|---|
| `warning` | 2 × 0.12 s, 0.08 s apart (today's behaviour, `backend/sinks.py`) | Posture, break, noise reminders | Student's `buzzer_enabled` |
| `gentle` | 1 × 0.3 s | Same reminders for the elementary profile | Student's `buzzer_enabled` |
| `nudge` | 1 × 0.08 s chirp | Guardian nudge | Not mutable during an assignment |
| `enforcement` | 3 × 0.15 s | Enforcement alert | Family rule `enforcement_buzzer`, not the student's `buzzer_enabled` |

---

## 6. Assignments and verification

### 6.1 The assignment (one schema everywhere)

```json
{
  "assignment_id": "a-0142",
  "household_id": "h-17", "thing_id": "desk001", "student_id": "s-5",
  "created_by": "guardian:u-3",
  "kind": "homework",
  "title": "Math worksheet 4.2", "subject": "math",
  "work_type": "paper",
  "start_after": "2026-12-01T17:00:00+07:00",
  "due_by": "2026-12-01T20:00:00+07:00",
  "expected_minutes": 45,
  "handin_methods": ["photo", "mark_done"],
  "handin_default": "photo",
  "allow_late": true,
  "repeat": null,
  "state": "SCHEDULED", "redo_count": 0, "seen_at": null
}
```

| Field | Values / rule |
|---|---|
| `kind` | `study_block` (no hand-in; `handin_methods` empty) or `homework` |
| `work_type` | `paper`, `screen`, `mixed`. Sets report expectations and the default `handin_methods` (`paper` → `photo`; `screen` → `file`; `mixed` → `photo` + `file`) |
| `handin_methods` | Any of `photo`, `file`, `mark_done`. The guardian chooses; `handin_default` is pre-selected on the Console |
| `subject` | From a fixed list (math, science, Thai, English, social studies, other) or custom text |
| `allow_late` | When true, a hand-in is still accepted up to **24 h after `due_by`** (the late window, fixed in v3) and tagged **Late**; after that the assignment stays `OVERDUE` |
| `repeat` | `null`, or `{ "days": ["MON", "WED"], "until": "…" }`. The cloud expands repeats into individual assignments |
| Times | Stored in UTC; shown in the household timezone (default `Asia/Bangkok`) |

**Precedence:** family rules (`settings` Shadow) apply to every assignment. An assignment carries no per-assignment rules in v3.

The `assignments` Shadow carries the same objects in compact form (§9.3), capped at the next 24 h and 20 items to stay inside the Shadow size limit.

### 6.2 Lifecycle on the edge

The `AssignmentManager` on the Pi runs the state machine in §3.2:

- **Persists** the assignment state and the ledger to SQLite every 10 s and on every transition.
- **On restart during an active assignment**, it writes an `OFFLINE` run from the last checkpoint to now, then resumes.
- **Reports** every transition on the `assignment` topic (QoS 1, durable outbox) and in `assignments.reported.states`.
- **On close** (`SUBMITTED`, `FINISHED`, `OVERDUE`), it publishes the window summary (§6.5) on the `assignment` topic.

### 6.3 Evidence ledger

The `EvidenceLedger` is its own classifier, keyed by assignment, not by FocusGuard session. One assignment can span several sessions (absence timeout, restarts), so the ledger reads the engine snapshot each second and doesn't rely on session accounting.

Every second of `ACTIVE`/`PAUSED` time lands in exactly one category:

| Category | When |
|---|---|
| **On task** | Present, with a fresh or bracketed `WRITING` / `READING` verdict |
| **Screen** | Present, fresh or bracketed `SCREEN_WORK` |
| **Off task** | Present, fresh or bracketed `PHONE_IN_USE` / `HEAD_DOWN` / `OTHER` |
| **Break** | Presence false (any duration), or the student is in a manual break |
| **Unverified** | Present, but no fresh or bracketed verdict. Each run has a reason: `no_check`, `unclear`, `budget_exhausted`, `ai_unavailable`, `camera_dark`, `no_person_seen`, `camera_moving`, `chair_unavailable`, `model_unknown`, `sensors_stale`, `lock_violation` |
| **Paused** | State `PAUSED` |
| **Offline** | The edge wasn't running (from the checkpoint gap, §6.2) |

**Attempts.** Redo starts a new attempt. The ledger is keyed by `(assignment_id, attempt)`, where `attempt = redo_count + 1`; each attempt has its own window summary (§6.5) carrying `attempt`. The report shows the latest attempt in full and earlier attempts as one summary line each.

**Bracketing.** The time between two consecutive checks counts as their category/label only if:

- both checks returned the **same** label, or both returned an `on_task` label (`WRITING` ↔ `READING`, which bracket together as `on_task`; off-task labels `PHONE_IN_USE`, `HEAD_DOWN`, `OTHER` still require the same label on both sides);
- there was no presence change and no posture of `NO_PERSON` / `UNKNOWN` in between;
- the gap is at most **2 min** (initial).

Otherwise that time is unverified (`no_check`).

**Residual risk:** off-task activity *between* two agreeing checks is counted as their label. Random spot checks with no minimum gap make this hard to plan around but don't eliminate it. E3 and E7 measure it as false-verified time.

**Tamper signals:**
- `camera_dark`: mean frame luma below a floor while the chair is occupied. This is a separate metric from the display-only `lux_estimate`.
- `no_person_seen`: the chair is occupied but the posture model sees nobody. This catches a backpack on the seat.
- `lock_violation`: §3.3.

They are reasons, not accusations.

### 6.4 Hand-in (homework only)

The student presses "Hand in" on the Student Console and uses one of the methods the assignment allows. The report always shows the method as its **evidence strength**:

| Method | How | Evidence strength |
|---|---|---|
| `photo` | Capture mode at the desk (below) | **AI-checked photo**, taken live at the desk |
| `file` | Upload from the Console (a laptop or phone browser on the same Wi-Fi): image, screenshot or PDF, up to 10 MB, first 5 pages checked | **AI-checked file** (could have been made anywhere) |
| `mark_done` | Tap "Finished", with an optional note or link | **Self-reported**, no AI check |

**Photo capture mode:**

1. Pan tracking pauses with the camera at its home position.
2. The Console shows a local-only preview of the page area, the one exception to the window lock's preview rule.
3. The Pi detects the page outline (largest quadrilateral) and crops to it.
4. A crop that contains a face is rejected with "move the page into the frame".
5. The student sees the exact image and confirms it, or retakes.

**Upload path** (photos and files):

1. The Pi calls `POST /v1/devices/{thingId}/handins` and gets a `handin_id` plus presigned S3 PUT URLs, each with a size limit.
2. The Pi uploads the files directly to S3, then calls `POST /v1/devices/{thingId}/handins/{handin_id}/submit`.
3. An S3 event starts the hand-in Lambda. It renders PDF pages to images (≤ 5 pages, each within the model's image size limit), calls the vision model, and writes the verdict to DynamoDB.
4. The Lambda publishes the result on `parentsense/v1/{thingId}/handin/result`. The edge moves the assignment to `SUBMITTED`.
5. **Offline:** the hand-in is queued on the Pi's disk and deleted after upload. The assignment stays `HANDIN_PENDING`, and the ledger stops at the moment of hand-in.
6. **Errors** (upload failed, model unavailable) keep `HANDIN_PENDING`, with an error and a retry on the Console. The student can switch to `mark_done` if the assignment allows it.

**Verdict:**

```json
{ "handin_id": "hi-88", "method": "photo", "matches_subject": "YES",
  "material": "printed math worksheet", "completion": "MOSTLY", "confidence": 0.82,
  "evidence": "Most of the 12 questions have handwritten working; questions 11–12 appear blank.",
  "reuse_suspected": false, "late": false }
```

- `completion` is one of `EMPTY`, `PARTIAL`, `MOSTLY`, `COMPLETE`, `UNCLEAR`. `mark_done` gives `SELF_REPORTED`.
- **Reuse check (a weak signal):** a perceptual hash (images) or content hash (files) is compared with the household's earlier hand-ins. The hashes are kept in DynamoDB for a year (they outlive the 30-day S3 copy). Re-photographing or re-saving can defeat it; E4 measures how often.
- The photo or file is kept in S3 for 30 days and shown to the guardian and the student next to the verdict.
- The guardian marks it **Accept** or **Redo** (with a new `due_by`).
- **Limits:** the check judges whether the work looks done. It doesn't grade correctness, and reading handwriting is unreliable.

### 6.5 Window summary and report

On close, the edge publishes a **window summary**:

- the ledger totals by category and reason;
- `phone_parked` time;
- environment, posture and movement aggregates for the window's time range, using the PR #4 `session_summary.py` functions over the window instead of a session;
- the hand-in reference, if any.

Example report (illustrative, not measured):

| Math worksheet 4.2 · homework · 17:32–18:24 | |
|---|---:|
| Hand-in | ✅ AI-checked photo · mostly complete (0.82) · matches math |
| On task (paper) | 34 min |
| Screen (content not verified) | 3 min |
| Off task | 4 min (3 phone episodes, 1 head down) |
| Break | 6 min |
| Unverified | 5 min (3 min `no_check`, 2 min `camera_moving`) |
| Paused / offline | 0 min / 0 min |
| Phone parked | 41 min |
| Room | 29.6 °C avg, noise −36 dBFS avg (relative) |
| Posture | 61 % `GOOD` of valid posture time |
| Evidence photos | 3 (2 phone in use, 1 slouch) · 1 disputed by the student |

A **study block** report has the same rows without the hand-in, plus "finished at 45 of 45 min" (or "finished early").

### 6.6 Anti-gaming

| Workaround | Answer | Residual limit |
|---|---|---|
| Switch the desk to demo mode, use a browser camera, change engine settings | Window lock (§3.3); rejected changes logged as `lock_violation`; simulator data rejected for assignments | Physical tampering with the Pi |
| Holds a pen and scrolls a phone on their lap | Hand-in check judges the output (homework); repeated lean with no writing visible escalates to tier 3 | Lap is out of view; study blocks have no hand-in |
| Learns when checks happen | T4 spot checks with no minimum gap | Off-task between two agreeing checks (§6.3) |
| Covers the camera, leaves the frame, backpack on the chair, unplugs the Pi | **Unverified** with a reason (`camera_dark`, `no_person_seen`, `offline`), never on task | The guardian must read the reasons |
| Uses the phone out of view | Phone parking zone; "phone parked" time in the report | A second phone |
| Re-shows an old page or re-uploads an old file | Reuse check (weak signal) | Re-photographing, re-saving, someone else's work |
| Taps "Finished" without doing it | Shown as **self-reported** | The guardian decides how much to trust it |
| Pauses sharing | Allowed; shown as paused time | By design |

The headline quality metric is the **false-verified rate**: time the ledger calls "on task" while the student was off task (§11, E7).

### 6.7 Evidence photos

The guardian chooses, per kind of event, whether the desk keeps a photo of it. Photos make a verdict checkable by both sides: the guardian can see what happened, and the student can show a mistake. This is a deliberate simplification for the course demo: a photo is the **full camera frame**, not a crop (see §8.3 for the hardening a real deployment needs).

**Family rule** `evidence_photos` (§8.2), one switch per kind, all off by default:

| Kind | Taken when | Example |
|---|---|---|
| `off_task` | The ledger records an off-task episode: `PHONE_IN_USE`, `HEAD_DOWN` or `OTHER` (§6.3) | Phone in hand |
| `posture` | A `POSTURE_WARNING` (slouch) or `LEAN_WARNING` fires | Slouching over the desk |

Rules:

- **Assignments only.** Never in self time, never while `PAUSED`, never in capture mode.
- **One photo per episode**, taken at the frame that confirmed it; at most one per kind every 5 min and 20 per assignment (initial limits).
- **The student always knows.** When a photo is taken, the Console shows it for a few seconds with "Photo saved for your guardian: phone in use" and a **"That's not right"** button. A dispute is stored with the photo and shown in the report. "What my guardian sees" lists the active photo kinds and every photo of the current assignment.
- **Upload** reuses the hand-in path (§6.4): presigned S3 PUT, a disk queue while offline, the Pi copy deleted after upload, S3 30-day TTL. A metadata item in DynamoDB holds `evidence_id`, `assignment_id`, `kind`, `label`, `at`, `disputed`.
- **Portal:** the report timeline marks episodes that have a photo; tapping opens it (presigned GET). The guardian can delete a photo early.
- Turning a kind on or off applies from the next assignment, and the Console shows the change.

---

## 7. AI features

### 7.1 Activity judge

§5: a cascade with a closed loop on the edge (ledger, confirmation check, enforcement alert, hint suppression).

### 7.2 Hand-in check

§6.4: a vision model on the photo or file the student hands in.

### 7.3 Reports with personas

- **When:** per assignment on close, weekly per student, and on request from the portal.
- **Input:** text only, never images. The window summary, the hand-in verdict, and activity aggregates with material tags.
- **Numbers are computed deterministically.** The LLM writes the narrative and must reference fields by name. The portal renders numbers from data, not from the LLM's text, and falls back to a template when the model is unavailable.
- **Personas:** Supportive (default) or Asian Parent Mode. Both connect environment, body, activity and output, e.g. "34 min on the worksheet, then the desk reached 31 °C and 3 phone pickups followed; questions 11–12 look unfinished".
- Weekly reports show **trends** for that student. Supportive shows no comparison with anyone. Asian Parent Mode adds the fictional cousin (below), never a real child.

**Persona presets.** Picking a persona in Family rules (P-03) sets these rules once; each can be changed afterwards, and the Portal shows "Custom" when one differs from the preset:

| Rule | Supportive | Asian Parent Mode |
|---|---|---|
| `spot_checks` | `normal` (T4 mean ~90 s) | `frequent` (T4 mean ~45 s) |
| `enforcement_buzzer` | Off (elementary) / on (lower secondary) | On |
| `ai_images` | On | On |
| `evidence_photos.off_task` | Off | On |
| `evidence_photos.posture` | Off | On |
| Peek rate limit | 6 per hour | Unlimited |
| Nudge presets | Encouraging | Asian Parent (below) |
| Report narrative | Warm, specific | Disappointed but loving, specific |

**Asian Parent Mode wording.** The LLM narrative and the template fallback follow these rules: the numbers are always the real ones; the tone is high expectations with care underneath; it never insults the child, their body or their intelligence. Examples (illustrative):

- Report: "34 minutes on task. Good. But 4 minutes on the phone? The worksheet will not finish itself. Questions 11 and 12 are still empty."
- Hand-in accepted: "Complete. This is what I expect every time."
- Study block finished early: "Finished early, 22 of 30 minutes. Early is not finished."

**The fictional cousin.** In Asian Parent Mode, the weekly report (P-09) and the assignment report (P-08) add one comparison line with a cousin who doesn't exist: "Your cousin did 4 h 15 min this week." The cousin's figure is the student's own figure × a factor between 1.10 and 1.35 (seeded by week, so it is stable on reload), rounded to 5 min; when the student improves, so does the cousin. The guardian can name the cousin (`cousin_name`, default "your cousin"). A footnote in small print says "Cousin is fictional. Comparison for fun." The cousin never appears on the Student Console.

**Nudge presets** (the guardian can still type a custom message, ≤ 80 chars):

| Supportive | Asian Parent Mode |
|---|---|
| "Keep going, 10 more minutes!" | "Your cousin is still studying." |
| "Nice focus today." | "Phone. Now. In the parking spot." |
| "Time for a short break?" | "Sit up straight. Doctors don't slouch." |
| "Proud of you." | "Mom is watching. Lovingly." |

### 7.4 Guardian actions

| Action | Path | Guard |
|---|---|---|
| Create / edit / cancel assignment | Portal → API → DynamoDB → `assignments` Shadow | Shows "waiting for desk" until reported |
| Nudge (chirp + message) | Portal → API → `cmd` (TTL 30 s) → edge → `cmd/ack` | Assignment only; 3 per hour (initial) |
| Peek | `cmd` `capture_now` → T5 check → verdict on `activity` with the `cmd_id` | Assignment only; 6 per hour in Supportive Mode, unlimited in Asian Parent Mode; tier 3 only with `ai_images` and budget; shown on the Student Console; returns no image |
| Accept / Redo hand-in | Portal → API → `assignments` Shadow | — |
| Change family rules | Portal → API → `settings` Shadow → edge applies → reported | Shown on the Student Console; "waiting for desk" until reported |

`cmd/ack` statuses: `done`, `expired`, `not_in_assignment`, `rate_limited`, `rejected`. The portal shows `device_offline` if no ack arrives within the TTL.

### 7.5 Guardian notifications (optional extra, not MVP)

Build only after everything else works.

- **Channel:** LINE Messaging API or web push (to choose).
- **Events:** hand-in received, assignment overdue, sharing paused during an assignment. Not every off-task episode.
- **Path:** ingest Lambda (on `assignment` state changes) → notification Lambda → channel. Payloads carry the assignment title and status only.
- **Guards:** per-event toggles, quiet hours, one message per event.

---

## 8. Family settings and privacy

This is a course project, so legal review is out of scope. A real deployment would need one (e.g. Thai PDPA rules for minors). The design keeps simple, visible rules.

### 8.1 Transparency rules

1. Monitoring runs only inside assignments.
2. The student can pause; the guardian sees the pause.
3. The Student Console always shows **"What my guardian sees"** (rendered by the same sharing filter the cloud bridge uses), the active family rules, and an indicator whenever a check runs ("sent to cloud AI" for tier 3). This applies to every age; only the wording differs.
4. No live camera feed: the guardian sees verdict text, hand-ins, and evidence photos of the kinds the family turned on (§6.7). The student sees every photo when it is taken.

### 8.2 Settings

| Group | Fields | Who changes it | During an assignment |
|---|---|---|---|
| **Family rules** (`settings` Shadow) | `enforcement_buzzer`, `spot_checks` (`off` \| `normal` \| `frequent`; T4 mean interval ~90 s / ~45 s), `ai_images`, `evidence_photos` (`off_task`, `posture`; §6.7), `age_profile` (`elementary` \| `lower_secondary` \| `solo`), `report_persona` (`supportive` \| `asian_parent`; applies a preset, §7.3), `cousin_name` | Guardian | Read-only on the Pi |
| **Comfort** (existing `Settings`) | `posture_warning_seconds`, `lean_warning_seconds`, `noise_warning_seconds`, `environment_warning_seconds`, `warm_warning_c`, `warning_cooldown_seconds`, `break_interval_minutes`, `eye_break_interval_minutes`, `break_duration_seconds`, `noise_warning_dbfs`, `quiet_dbfs`, `adaptive_reminders`, `buzzer_enabled`, `self_checks` (activity checks in self time, off by default), `self_buzzer` (enforcement alert in self time, off by default) | Student (the guardian may propose) | Editable |
| **Engine / device** (existing `Settings`) | `occupancy_pause_seconds`, `occupancy_end_minutes`, `sensor_stale_seconds`, `confidence_min`, `auto_session`, `weights`, `cloud_ai_consent` (superseded by `ai_images`), plus mode and vision source | Admin (Console PIN) | Locked (§3.3) |
| **Self sharing** | `self_sharing.environment`, `self_sharing.posture`, `self_sharing.session_reports` | Student | n/a |

**Age profile defaults** (initial; adjust after testing):

| Default | Elementary (P1–P6) | Lower secondary (M1–M3) |
|---|---|---|
| `expected_minutes` | 20–30 min | 45 min |
| Break interval | 20–25 min | 40–45 min |
| Reminder sound | `gentle` | `warning` |
| Console wording | Simple, icon-led | Standard |

### 8.3 Images

| Image | Where it goes | Kept |
|---|---|---|
| Check image for tier 2 (whole frame) | Pi RAM | Never written to disk; discarded after the detector returns |
| Check image for tier 3 (whole frame, head included; §5.4) | Vision-check Lambda, in memory | Never stored; request-body and model-invocation logging off |
| Hand-in capture preview | Pi → Student Console, local only | Not stored |
| Hand-in photo or file | Pi disk queue until uploaded → S3 | Pi copy deleted after upload; S3 30-day TTL |
| Evidence photo (§6.7), full frame | Pi disk queue until uploaded → S3; shown to the student on the Console and to the guardian in the Portal | Only for kinds the family turned on; Pi copy deleted after upload; S3 30-day TTL; the guardian can delete early |
| Development data (`learning_mode`, debug buffer) | Development builds only | Never on household devices (build-time switch, not a runtime setting) |

Keypoints, landmarks, embeddings and audio never leave the Pi. The workspace `CLAUDE.md` records this boundary.

**Limitation (owner decision, 2026-12-02).** Tier-3 check images are whole frames, so the cloud AI sees the student's face and room for each check (RAM only, never stored, never logged). This replaces the earlier below-the-shoulders crop, which was too uninformative with a front-facing camera. A real deployment would narrow it (higher or vertical mount for desk-only crops, or an on-device model).

**Demo simplification and hardening path.** Evidence photos are full frames, so they can show the student's face, room and anyone passing by. That is accepted for the course demo. A real deployment would, in order: crop to the desk region for `off_task` (and for tier-3 check images, once a camera mount allows it); keep photos on the Pi (encrypted at rest) instead of S3, and let the Portal pull one on demand through IoT Core, encrypted end to end for the guardian's browser, with no IoT Rule on that topic; show the guardian a view log the student can see.

### 8.4 Student Console (Pi, local)

The existing React dashboard, extended with:

- Live state, the current activity verdict, its tier and the check indicator.
- Assignments: list, open (marks seen), Start, Pause/Resume, Finish (study block), Hand in (homework), result and guardian decision.
- **"What my guardian sees"**, the family rules, and the lock status.
- Comfort settings, self sharing, and an inbox for the guardian's proposals.
- Private self-time stats.

It is served on the LAN (backend bound to `0.0.0.0`) and works fully offline. The API is in §9.5.

---

## 9. Data contracts

### 9.1 MQTT (AWS IoT Core, TLS, per-device X.509 certificate)

Edge → cloud. Every payload carries `schema_version`, `thing_id`, `ts` (Pi UTC), `source` (`hardware` | `simulator`), `clock_synced`, and, during an assignment, `assignment_id`.

| # | Topic | Source | Cadence (initial) | Content | Sent when |
|---|---|---|---|---|---|
| 1 | `parentsense/v1/{thingId}/chair` | Smart Chair via `ChairAdapter` | On occupancy change; per motion episode | `occupied`, episode `duration_ms`, `gyro_rms_deg_s`, `accel_dyn_g`, IMU health | Assignment; or `self_sharing.posture` |
| 2 | `parentsense/v1/{thingId}/environment` | DHT11 + I2S mic | 10 s while occupied, 60 s idle | `temperature_c`, `humidity_percent`, `noise_dbfs` | Assignment; or `self_sharing.environment` |
| 3 | `parentsense/v1/{thingId}/posture` | Camera + posture model | On label change + every 5 s while occupied | Label, confidence, `model`, `tracker_state`, FPS | Assignment; or `self_sharing.posture` |
| 4 | `parentsense/v1/{thingId}/activity` | Activity cascade | Per verdict | Label, confidence, tier, trigger, `check_id`, `cmd_id` (for Peek), `phone_parked`, evidence | Assignment |
| 5 | `parentsense/v1/{thingId}/assignment` | `AssignmentManager` + `EvidenceLedger` | On every transition; window summary on close (QoS 1, outbox) | State, transition time, ledger totals, hand-in reference | Always |
| 6 | `parentsense/v1/{thingId}/session` | Engine session summary | Session end (QoS 1, outbox) | PR #4 `structured_summary` for self time | `self_sharing.session_reports` |
| 7 | `parentsense/v1/{thingId}/health` | Edge | 60 s | Online, versions, Pi temperature, outbox depth, clock sync, lock status; never occupancy | Always |

Cloud → edge:

- **Named Shadow `settings`**: family rules and comfort proposals (desired); applied values, `self_sharing`, `sharing_paused` and overrides (reported).
- **Named Shadow `assignments`**: upcoming assignments and guardian decisions (desired); states (reported).
- `parentsense/v1/{thingId}/cmd`: `nudge`, `capture_now`, `calibrate_posture`. Each has a `cmd_id` and `expires_at`; the answer goes on `parentsense/v1/{thingId}/cmd/ack`.
- `parentsense/v1/{thingId}/handin/result`: hand-in verdicts.

**Ingest rules (order-independent):**

- An assignment message (topics 1–4 with an `assignment_id`) is accepted if that assignment exists for this Thing and the message's own `ts` falls within the assignment's time range (`start_after` minus a 10 min slack, up to `due_by` plus the 24 h late window when `allow_late`). It doesn't depend on the order in which the outbox replays.
- `source=simulator` is rejected for assignments in production. Only the `dev` cloud stage accepts it, for development builds (§3.3).
- Self-time messages are accepted only for the scopes in the reported `self_sharing`.
- Accepted topics 1–4 are republished to `parentsense/v1/live/{householdId}/{thingId}/{topic}` for the live view. Browsers never subscribe to device topics directly.

The device's IoT policy allows publishing only to its own topics and subscribing only to its own Shadows, `cmd` and `handin/result`.

Raw chair facts, raw IMU samples, MACs, `boot_id`, frames and landmarks are never published.

### 9.2 Device HTTPS APIs (API Gateway, IAM auth via the AWS IoT credentials provider)

The role policy scopes each device to its own `thingId` (policy variable `${credentials-iot:ThingName}`).

```
POST /v1/devices/{thingId}/vision-check
  body:  { "image_jpeg_b64": "...", "check_id": "c-901", "trigger": "T4", "assignment_id": "a-0142",
           "context": { "posture": "LEAN_FORWARD", "occupied": 1, "accel_dyn_g": 0.04,
                        "noise_dbfs": -34.2, "temperature_c": 29.8,
                        "tier2": { "top": "book", "score": 0.41 } } }
  200:   { "activity": "WRITING", "confidence": 0.86, "material": "math worksheet",
           "evidence": "Pencil on a printed worksheet; both hands on the desk.", "model": "...", "latency_ms": 0 }
  403:   identity ≠ thingId, or ai_images off
  429:   daily budget exhausted (the edge records UNCLEAR, budget_exhausted)

POST /v1/devices/{thingId}/handins
  body:  { "assignment_id": "a-0142", "method": "photo" | "file" | "mark_done",
           "files": [ { "name": "p1.jpg", "content_type": "image/jpeg", "bytes": 182344 } ],
           "note": "...", "link": "..." }
  200:   { "handin_id": "hi-88", "uploads": [ { "name": "p1.jpg", "put_url": "...", "max_bytes": 10485760 } ] }
         // mark_done: no uploads; the result is published immediately with completion SELF_REPORTED

POST /v1/devices/{thingId}/handins/{handin_id}/submit
  202:   { "status": "CHECKING" }   // result arrives on handin/result

POST /v1/devices/{thingId}/evidence
  body:  { "evidence_id": "ev-31", "assignment_id": "a-0142", "kind": "off_task" | "posture",
           "label": "PHONE_IN_USE", "at": "...", "bytes": 64211 }
  200:   { "put_url": "...", "max_bytes": 524288 }
  403:   identity ≠ thingId, or that kind is off in evidence_photos

POST /v1/devices/{thingId}/evidence/{evidence_id}/dispute
  body:  { "note": "it's a calculator" }
```

- The vision model runs with a strict JSON schema; output that doesn't match becomes `UNCLEAR`.
- The vision-check Lambda stores nothing except a metadata log (device, trigger, tier, latency, cost).
- The provider adapter uses Google Cloud Gemini behind the vision-check contract.

### 9.3 Shadow examples

```json
// named shadow "settings"
{ "desired":  { "config_version": 6,
                "family": { "enforcement_buzzer": true, "spot_checks": "frequent", "ai_images": true,
                            "evidence_photos": { "off_task": true, "posture": false },
                            "age_profile": "lower_secondary", "report_persona": "asian_parent",
                            "cousin_name": "Cousin Bank" },
                "comfort_proposal": { "request_id": "r-06", "break_interval_minutes": 45 } },
  "reported": { "config_version": 6,
                "family": { "enforcement_buzzer": true, "spot_checks": "frequent", "ai_images": true,
                            "evidence_photos": { "off_task": true, "posture": false },
                            "age_profile": "lower_secondary", "report_persona": "asian_parent",
                            "cousin_name": "Cousin Bank" },
                "comfort_proposal": { "request_id": "r-06", "status": "DECLINED" },
                "self_sharing": { "environment": false, "posture": false, "session_reports": true },
                "sharing_paused": false } }

// named shadow "assignments" (compact; ≤ 20 items, next 24 h)
{ "desired":  { "version": 14, "items": [
                  { "id": "a-0142", "kind": "homework", "title": "Math worksheet 4.2", "subject": "math",
                    "work_type": "paper", "start_after": "...", "due_by": "...", "expected_minutes": 45,
                    "handin_methods": ["photo", "mark_done"], "handin_default": "photo", "allow_late": true } ],
                "decisions": { "a-0139": { "action": "REDO", "due_by": "...", "note": "Show the working for Q5" } },
                "cancelled": ["a-0140"] },
  "reported": { "version": 14,
                "states": { "a-0142": "SCHEDULED", "a-0139": "SCHEDULED", "a-0140": "CANCELLED" },
                "seen": { "a-0142": "2026-12-01T16:20:00Z" } } }
```

- The edge applies `items`, `decisions` and `cancelled`, then reports `version`, so the delta clears.
- Chair firmware settings stay out of the Shadows (`ChairClient.set_config` only reaches the chair during occupied radio windows).

### 9.4 Guardian Portal API (Cognito JWT; every call checks household → device)

| Method & endpoint | Purpose |
|---|---|
| `GET /v1/me` | Membership, role, households |
| `POST /v1/households`, `POST /v1/households/{householdId}/invites`, `DELETE /v1/households/{householdId}/members/{userId}` | Households and members |
| `POST /v1/households/{householdId}/devices/pair` | Pair a desk with the code shown on the Student Console |
| `GET /v1/households/{householdId}/students`, `POST …/students` | One student per desk |
| `GET /v1/devices/{thingId}/status` | Online, last seen, health, lock status, current assignment and state, live snapshot (latest topics 1–4) |
| `GET /v1/assignments?thingId=&state=&from=&to=` | List assignments, with sync status (`waiting_for_desk` / `synced`) |
| `POST /v1/assignments`, `PATCH /v1/assignments/{assignmentId}`, `DELETE /v1/assignments/{assignmentId}` | Create (incl. `repeat`), edit, cancel |
| `GET /v1/assignments/{assignmentId}/report` | Window summary, timeline, hand-in, narrative |
| `GET /v1/handins/{handinId}` | Verdict + presigned GET URLs for the files |
| `POST /v1/handins/{handinId}/decision` | Accept / Redo (with `due_by`) |
| `GET /v1/assignments/{assignmentId}/evidence`, `DELETE /v1/evidence/{evidenceId}` | Evidence photos (metadata + presigned GET URLs, dispute notes); delete one early |
| `GET /v1/devices/{thingId}/history?metric=&from=&to=` | Time-series ranges |
| `POST /v1/devices/{thingId}/cmd`, `GET /v1/cmd/{cmdId}` | Nudge / Peek and their result |
| `GET /v1/devices/{thingId}/settings`, `PATCH /v1/devices/{thingId}/settings` | Family rules; comfort proposals |
| `GET /v1/students/{studentId}/weekly?week=` | Weekly trend report |
| `DELETE /v1/households/{householdId}/data` | Delete the household's stored data |

### 9.5 Student Console local API (Pi backend)

New routes on the existing FastAPI backend, alongside today's `/api/...` routes and the `/api/live` WebSocket (which gains assignment, activity and lock fields):

| Method & route | Purpose | Notes |
|---|---|---|
| `GET /api/assignments` | Current and upcoming assignments, with state | From the `assignments` Shadow cache |
| `POST /api/assignments/{assignmentId}/seen` | Mark seen | |
| `POST /api/assignments/{assignmentId}/start` | Start | 409 if another is active |
| `POST /api/assignments/{assignmentId}/pause`, `/resume` | Pause / resume sharing | |
| `POST /api/assignments/{assignmentId}/finish` | Finish a study block | |
| `GET /api/assignments/{assignmentId}/ledger` | Live ledger totals and timeline | |
| `POST /api/assignments/{assignmentId}/handin/capture` | Enter photo capture mode | Pauses pan tracking |
| `GET /api/assignments/{assignmentId}/handin/preview.jpg` | Capture-mode preview | Only in capture mode |
| `POST /api/assignments/{assignmentId}/handin/photo` | Confirm the captured photo | |
| `POST /api/assignments/{assignmentId}/handin/file` | Streaming file upload | Own size limit (10 MB), exempt from today's 16 KB body limit |
| `POST /api/assignments/{assignmentId}/handin/done` | `mark_done` with note/link | |
| `GET /api/assignments/{assignmentId}/handin` | Upload/check status, verdict, guardian decision | |
| `POST /api/assignments/{assignmentId}/handin/retry` | Retry a failed upload | |
| `GET /api/assignments/{assignmentId}/evidence` | Photos of this assignment, with upload status and disputes | Shown in "What my guardian sees" |
| `GET /api/evidence/{evidenceId}.jpg` | One photo, until it is uploaded | Local only |
| `POST /api/evidence/{evidenceId}/dispute` | "That's not right", with an optional note | Forwarded to the cloud |
| `GET /api/activity/current` | Current verdict, tier, check-in-progress, sent-to-cloud | Also pushed on `/api/live` |
| `GET /api/guardian-view` | "What my guardian sees" | Rendered by the sharing filter |
| `GET /api/family-rules` | Family rules and lock status | Read-only |
| `GET /api/proposals`, `POST /api/proposals/{requestId}/decision` | Comfort proposals from the guardian | |
| `GET /api/self-sharing`, `PATCH /api/self-sharing` | Self-time sharing | |
| `PATCH /api/settings` | Comfort fields (any time); engine fields only when unlocked | 423 during an assignment |
| `GET /api/pairing` | Pairing code for the portal | Needs the Console PIN once paired |
| `POST /api/admin/unlock` | Admin unlock with the Console PIN | Logged |
| `GET /api/camera/zones`, `PUT /api/camera/zones` | Camera home view and phone parking zone (§5.3), as normalised rectangles in the home view | Admin only; stored with the posture calibration; 423 during an assignment |

### 9.6 Error and empty states the UI must show

| State | Where | Shown as |
|---|---|---|
| Device offline | Portal | "Desk offline since hh:mm"; assignments show "waiting for desk" |
| Clock not synced | Console, portal | "Auto-start paused until the desk's clock syncs"; times flagged |
| Hand-in uploading / checking / failed | Console, portal | Progress; on failure, Retry and (if allowed) "Mark as done instead" |
| AI unavailable / budget exhausted | Console, report | Checks show `UNCLEAR` with the reason; time is unverified |
| Lock violation | Console, report | "A setting change was blocked during the assignment" |
| No assignments | Both | Empty state with "Create assignment" (portal) / self-time view (Console) |
| Sharing paused | Portal | "Paused at hh:mm by the student" |


### 9.7 Contracts and generated clients

Nothing that calls an HTTP API hand-writes its types or requests.

| Producer (OpenAPI source) | Consumer | Generated with |
|---|---|---|
| Pi backend (§9.5 and today's `/api/...`) | Student Console (`frontend/`) | `@hey-api/openapi-ts` (fetch client, TypeScript types, TanStack Query options) |
| Portal API (§9.4) | Guardian Portal (`portal/`) | `@hey-api/openapi-ts`, same setup |
| Device HTTPS APIs (§9.2) | Pi backend (`cloud_bridge`, vision client, hand-in upload) | `openapi-python-client` |

- **Every route declares its response type** (pydantic model or `TypedDict`), so the OpenAPI document is complete. A route without one fails a check.
- **The OpenAPI document is exported by a script, not from a running server** (e.g. `python -m backend.openapi`), committed next to the client, and regenerated in CI. CI fails when the committed client is stale.
- **Shared payloads live in one Python package, `contracts/`**: the assignment schema (§6.1), the state enum (§3.2), ledger categories and reasons (§6.3), activity labels (§5.5), MQTT payloads (§9.1) and Shadow documents (§9.3). The edge and every cloud function import it, so the MQTT and Shadow shapes (which have no OpenAPI) are shared rather than copied.
- Streaming and binary routes (MJPEG preview, file upload, CSV export) stay outside the generated client and are listed as exceptions.

---

## 10. Cloud components

| Component | Choice | Notes |
|---|---|---|
| Device connectivity | AWS IoT Core, one Thing and certificate per desk | Least-privilege policy per Thing |
| Settings + assignments | Named Device Shadows `settings`, `assignments` | Desired/reported; work while the device is offline; ~8 KB document limit, hence the item cap |
| Ingestion | IoT Rules → ingest Lambda | Schema, registry, assignment time-range check (§9.1), dedupe by event ID |
| Live view | IoT Rule republish → `parentsense/v1/live/{householdId}/…`; browser MQTT over WSS | Cognito identity-pool credentials; IoT policy attached per identity at join, client ID = `${cognito-identity.amazonaws.com:sub}`, subscribe/receive only on the household's live topics; detached when a member is removed |
| Time series | InfluxDB v2 on one small EC2 instance (Docker, same image as the local stack), HTTPS via a reverse proxy, token auth | The ingest Lambda writes over HTTPS, so no Lambda runs in a VPC and no NAT gateway is needed. Stopped between development and demos to save credits. Timestream for InfluxDB was rejected: hourly cost even when idle, plus VPC networking for the Lambdas |
| Records | DynamoDB | Households, Memberships, Students, Devices, Assignments, Ledgers (window summaries), HandIns (+ reuse hashes, 1 year), EvidencePhotos (metadata, disputes), Reports, ConfigRequests, Commands, Audit |
| Objects | S3 (SSE, 30-day lifecycle) | Hand-ins and evidence photos; presigned PUT (device) and GET (portal) |
| Vision | API Gateway (IAM) → vision-check Lambda → Gemini; S3 event → hand-in Lambda → Gemini | Daily budget per device |
| Reports | Report Lambda → Gemini (text); EventBridge Scheduler for weekly reports, repeat expansion and provisional overdue | Template fallback |
| Identity | Cognito user pool + identity pool | |
| Portal API | API Gateway HTTP API + Cognito JWT authorizer → one FastAPI app on Lambda (Mangum adapter), `cloud/api/` | Server-side household authorization on every call; publishes its OpenAPI document for the Portal's generated client |
| Hosting | S3 + CloudFront | Guardian Portal (`portal/`), a static React build |
| Observability | CloudWatch | No payload bodies or images in logs; budget alarm |
| Infrastructure as code | Terraform (`cloud/infra/`) | One personal AWS account on the Free Tier credits; a budget alarm is part of the stack |

S3 lifecycle and DynamoDB TTL deletions run asynchronously, so tests check the rule configuration rather than exact deletion times.

---

## 11. Evaluation plan

Ground truth comes from **adult volunteers** in staged and natural sessions. Calibration and test sets are split **by person**.

| Experiment | Comparison | Metrics |
|---|---|---|
| E1 Posture model + fusion | Each candidate posture model (MediaPipe rules, `posture_lab` models, …), camera only vs camera + chair; include head-out-of-frame framing | Macro-F1, `UNKNOWN` rate, false alerts, coverage, Pi FPS |
| E2 Cascade | Tier 1 only vs 1+2 vs 1+3 vs 1+2+3 | Activity macro-F1, `UNCLEAR` rate, crops leaving the Pi per hour, cost per hour, check→verdict latency p50/p95; calibrates tier thresholds |
| E3 Checks and bracketing | Spot-check mean interval × bracketing max gap | Verified coverage, **false-verified rate**, checks per hour |
| E4 Hand-in check | Model vs human labels on staged pages and files (empty → complete, several subjects, reuse attempts) | Completion accuracy / macro-F1, reuse detection rate |
| E5 Security and sharing | Scripted tests | Cross-household API/MQTT access denied; window lock blocks every route in §3.3; simulator data rejected; out-of-range assignment messages rejected; expired `cmd` dropped; no images in logs; S3/DynamoDB lifecycle rules configured |
| E6 Lifecycle and offline | Scripted state-machine runs | Every transition in §3.2; reboot mid-assignment gives an `OFFLINE` run; offline hand-in queues and uploads; provisional overdue reconciles |
| **E7 Red team** | Volunteers try every workaround in §6.6 | **False-verified minutes** (headline), share of gaming time classed off task or unverified |
| Performance | — | Tier-1 and tier-2 FPS on the Pi per model, Pi CPU temperature |

Qualitative: success and failure galleries from volunteer data only. Expected failures include occlusion, panning (`UNKNOWN`), dark scenes, multiple people, a phone used as a calculator, screen content, and messy handwriting.

---

## 12. Research track: on-device distillation (future work)

Can tier-3 verdicts train a small on-device desk-activity classifier, so that fewer checks escalate to the cloud over time?

- Data only from consented adult-volunteer sessions on development builds (§8.3).
- Fine-tune a small classifier (or the tier-2 head) and use it as an extra model behind `DeskDetector`.
- Measure escalation rate, held-out accuracy against **human** labels, and cloud cost per study hour, against the number of examples.

---

## 13. Build order

1. **Edge base:** bench-verify DHT11, mic, camera, servo and buzzer together on the Pi (`pi_hub/bench`) and record results in `BENCH_RESULTS.md`. Put the posture model behind the §5.0 contract; adapt the pan tracker.
2. **Assignments on the edge:** `AssignmentManager` (state machine + SQLite checkpoints), `EvidenceLedger`, `WindowLock`, and the §9.5 local API, with assignments loaded from a local fixture. Without activity verdicts, present time shows as unverified `no_check`.
3. **Cloud skeleton:** the `contracts` package and client generation (§9.7); IaC for IoT Thing/policy, Shadows, ingest Lambda, time-series DB, DynamoDB; `cloud_bridge.py` with the sharing filter and outbox; assignment CRUD and read-only reports on the portal.
4. **Activity cascade:** checks, desk crop, `ACTIVITY_SOURCE`, confirmation checks, buzzer patterns. Build tier 3 first (its verdicts bootstrap the evaluation set), then tier 2 once benchmarked.
5. **Hand-in:** capture mode, file upload, presigned S3 flow, hand-in Lambda, accept/redo.
6. **Identity and household:** Cognito, households, pairing, students, Console PIN.
7. **Interaction:** nudge/Peek, enforcement alert, persona reports, weekly reports, live view.
8. **Evaluation:** E1–E7.
9. **Optional extras:** guardian notifications (§7.5); distillation (§12).

### 13.1 MVP cut

The course demo needs the core loop end to end, not every feature. **MVP** is built first; **Later** waits until the MVP demo works.

| MVP | Later |
|---|---|
| Contracts package and generated API clients (§9.7) | Repeating assignments (`repeat`) |
| Assignments on the edge: state machine, ledger, window lock, local API, Console screens | File hand-in and PDF rendering; the reuse check |
| Cloud skeleton: IoT Thing, Shadows, ingest, DynamoDB, S3, InfluxDB on EC2, budget alarm | Tier-2 desk detector (only if the Pi benchmark leaves headroom) |
| Activity checks with tier 1 and tier 3 (spot checks, confirmation, enforcement buzzer) | Live view over MQTT/WSS (the MVP Portal polls `GET /v1/devices/{thingId}/status`) |
| Photo hand-in and mark as done; hand-in Lambda; Accept / Redo | Weekly reports, comfort proposals, self-time sharing, self-time checks |
| Evidence photos with dispute | Solo mode, Nudge presets beyond the fixed list, guardian notifications (§7.5) |
| Persona reports with the fictional cousin (assignment report only) | Distillation (§12) |
| Pairing, Cognito sign-in, one household, one student, Console PIN | Several guardians per household (invites) |
| Nudge and Peek | E1–E7 beyond what the demo needs |

The implementation plan is `docs/superpowers/plans/2026-11-30-parentsense-plan.md`.

---

## 14. Rubric mapping (summary)

| Criterion | Evidence |
|---|---|
| ≥ 5 sensor types | Seat contact switch, MPU6050 IMU, DHT11, I2S microphone, CSI camera (5 physical sensors) |
| ≥ 1 I2C sensor | MPU6050 |
| ≥ 2 sensors on the sensor node | Chair: seat contact + MPU6050 |
| ≥ 2 sensors on the gateway | Pi: DHT11 + I2S mic (+ camera) |
| Actuator | Pan servo (tracking) + buzzer |
| Camera | CSI camera via Picamera2 |
| Pretrained CV / keypoints | Chosen posture model (tier 1) + object detector (tier 2) |
| AI service | Gemini for tier-3 activity checks, hand-ins, and report narratives |
| Image output affects behaviour | Pan servo tracking; enforcement buzzer; hint suppression; ledger and portal; time-series logging |
| Quantitative / qualitative evaluation | E1–E4, E7 + FPS; failure galleries |
| MQTT ≥ 3 topics from different sources | Topics 1–4 (chair, environment, posture, activity), plus assignment/session/health |
| Server processes MQTT | IoT Rules → ingest Lambda |
| Time-series DB | InfluxDB v2 on EC2 |
| Dashboard: real-time + history | Guardian Portal (live + history + reports) and Student Console |

---

## 15. Open decisions

Decided:

- [x] Product: **ParentSense**, parent-first; a playful take on the over-controlling Asian parent stereotype. "Asian Parent Mode" is the headline persona.
- [x] Personas apply a preset of family rules once (§7.3); Asian Parent Mode turns on evidence photos and denser spot checks, uses its own nudge presets, and adds a fictional cousin comparison to guardian reports only.
- [x] Target: elementary (P1–P6) and lower secondary (M1–M3).
- [x] Assignment kinds: study block (no hand-in) and homework (hand-in).
- [x] Hand-in methods: photo / file / mark as done, shown as evidence strength. Retention 30 days.
- [x] Tier-3 check images (whole frames, head included, by owner decision; §5.4) are never stored. Evidence photos (§6.7) are full frames, opt-in per kind by the guardian, assignments only, 30-day S3 TTL, shown to the student at capture with a dispute button. Full frames are a demo simplification; §8.3 lists the hardening path. Boundary recorded in `CLAUDE.md`.
- [x] `SCREEN_WORK` shown separately, never counted as verified.
- [x] Out of scope: identifying who sits, rewards, grading correctness. Notifications are an optional extra.
- [x] Legal review out of scope for the course project.
- [x] Cloud runs in a personal AWS account on the Free Tier credits (not AWS Academy Learner Lab); infrastructure as code is Terraform.
- [x] Time-series database: InfluxDB v2 on one small EC2 instance (§10), not Timestream for InfluxDB.
- [x] Portal API: Python FastAPI on Lambda behind API Gateway with the Cognito authorizer; the other cloud functions are Python Lambdas too.
- [x] Two frontend apps: `frontend/` (Student Console) and `portal/` (Guardian Portal), sharing design tokens only.
- [x] API clients are generated from OpenAPI, never hand-written (§9.7), including today's Console ↔ Pi backend.

Still open (settled by testing or at implementation):

- [ ] Spot-check mean interval and bracketing max gap (E3).
- [ ] Tier-1 posture model (E1), and how a coarse model's "bad" maps onto the six labels.
- [ ] Tier-2 detector (Pi benchmark) and the tier thresholds (E2).
- [ ] Gemini project, approved processing locations, and a daily per-device activity-check budget.
- [ ] Live view transport: IoT Core WSS (current proposal) vs API Gateway WebSocket.
