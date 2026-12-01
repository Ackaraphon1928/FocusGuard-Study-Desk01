# ParentSense v3 — User Flows

> **Status:** design for a course final project. The MVP is built from it; [`ARCHITECTURE.md`](ARCHITECTURE.md#2-built-and-not-built) lists what is not built yet (file-upload hand-in, Portal P-09 to P-12, tier-2 detectors). Built screens follow these flows but may differ in wording and detail.
> **Date:** 30 November 2026
> **Source of truth:** `docs/Asian_Parent_V3_IDEA.md` (v3 rev. 2, commit `d8dc08f`). Section numbers like §3.2 refer to that spec. Where this file and the spec disagree, the spec wins. Report the conflict instead of following this file.
> **Feeds:** UI wireframes (Student Console + Guardian Portal), then cloud integration (§10, §13).
> **Human-readable copy:** published as the "ParentSense User Flows" artifact. This Markdown is the agent copy. Keep the two in sync.

---

## 0. How to read this

### Actors

| Actor | Device | Signs in? |
|---|---|---|
| **Guardian** | Guardian Portal (cloud React) on a phone or laptop | Yes: Cognito account |
| **Student** | Student Console (Pi-served React, `http://<pi>.local:8000`) on a laptop, tablet or phone browser on the home Wi-Fi | No cloud login. One student per desk; the Console *is* the student's identity |
| **Desk (edge)** | Pi backend: `AssignmentManager`, `EvidenceLedger`, `WindowLock`, activity cascade, buzzer | Per-device X.509 certificate |
| **Cloud** | IoT Core + Shadows, Lambdas, DynamoDB, S3, Gemini | — |

### Conventions

- **State names** are the §3.2 enum, in code font: `SCHEDULED`, `ACTIVE`, `PAUSED`, `HANDIN_PENDING`, `SUBMITTED`, `ACCEPTED`, `FINISHED`, `OVERDUE`, `CANCELLED`.
- **Screen IDs** (`C-…` for the Console, `P-…` for the Portal) are listed in §0.2. Each flow ends with the screens it touches. The wireframes use the same IDs.
- **API calls** are the spec's: Console local API (§9.5), Portal API (§9.4), Device HTTPS (§9.2), MQTT/Shadows (§9.1, §9.3).
- **"Waiting for desk"** means the cloud wrote a Shadow `desired` value and the edge hasn't reported it back yet (§7.4).
- Every number (timeouts, limits) is an initial design value from the spec, not a measurement.
- **Errors are toasts** (D15). The message column of each error table is the toast text. Lasting conditions (desk offline, clock not synced) stay as inline notices.

### 0.1 Calls made in this document

These fill gaps in the spec. Each is a proposal a builder can change without changing the product.

| # | Gap | Call | Why |
|---|---|---|---|
| D1 | Where the Console PIN is set | **On the Console, at the desk, during first-run setup.** Stored hashed in the Pi's SQLite, never sent to the cloud. The pairing code appears only after a PIN exists | Matches §9.5 ("`GET /api/pairing` needs the PIN once paired"); the guardian is at the desk anyway. Cost: a forgotten PIN is reset at the desk (factory reset), not remotely |
| D2 | How the cloud learns the pairing code | The Pi generates an 8-character code (10 min expiry) and reports its hash and expiry in the `settings` Shadow `reported.pairing`. `POST …/devices/pair` matches the hash | Uses the Shadow the device already owns; no new device route |
| D3 | Wi-Fi and certificate provisioning | Out of these flows. The desk arrives with Wi-Fi configured (Raspberry Pi Imager) and its IoT certificate installed | Course project; fleet provisioning is not in the spec |
| D4 | Manual break during an assignment | Reuses the existing `POST /api/control` `break` / `finish_break` actions (`backend/main.py`). State stays `ACTIVE`; the ledger counts the time as **Break** | §6.3 lists "manual break" but §9.5 has no route |
| D5 | Study block reaches `expected_minutes` | The Console shows "Goal reached · 45 of 45 min" with **Finish** as the main action. The block keeps running until Finish or `due_by` | §3.2 ends a block only on Finish or `due_by` |
| D6 | Editing an assignment | Edit only while `SCHEDULED`. After start the guardian can only Cancel | Avoids changing rules under a running ledger |
| D7 | Assignments more than 24 h ahead | Portal sync status shows **"Syncs to the desk 24 h before"**, then `waiting_for_desk`, then `synced` | The `assignments` Shadow carries only the next 24 h (§6.1) |
| D8 | When `HANDIN_PENDING` starts | When the student presses **Hand in** (as the spec says). Backing out of the method chooser or capture is "cancel hand-in" → `ACTIVE`, and the ledger resumes | Follows the §3.2 diagram exactly |
| D9 | Multi-page photo hand-in | Up to 5 pages per photo hand-in, each confirmed separately | Matches the 5-page check limit for files (§6.4) |
| D10 | Redo message | Redo carries an optional short note (≤ 140 chars) shown on the Console | Small schema addition to `decisions` (§9.3) |
| D11 | Peek or Nudge while `PAUSED` | Nudge works (chirp + message). Peek is acked `rejected` with reason `sharing_paused`; the portal shows "Paused, no check" | §5.2 gates checks on "not `PAUSED`" |
| D12 | Admin unlock during an assignment | Allowed with the PIN; logged. The rest of the window is **unverified `lock_violation`**, and the report says "Unlocked with the PIN at hh:mm" | The guardian holds the PIN, so this stays honest without blocking maintenance |
| D13 | Auto-start picked the wrong assignment | No switching after start. The student can Pause, or Finish (study block). Choosing happens before start | §3.2 allows choosing only before starting |
| D14 | Guardian cancels a running assignment | Console shows "Your guardian cancelled *title*"; the lock releases; the report keeps the partial ledger, marked cancelled | Cancel is terminal (§3.2) |
| D15 | How errors are shown | Every one-off failure is a **toast**: one sentence, at most one action (Retry), bottom centre above the action or tab bar; hides after 6 s unless it has an action. The screen still shows any lasting state (photo saved, still waiting). Lasting conditions are inline notices; destructive confirmations are dialogs | Product owner's preference (30 Nov 2026) |
| D16 | Self-time sessions | Unchanged engine behaviour: with `auto_session` on, a session starts when someone sits (chair occupied, or a confident camera person when the chair is missing), pauses after `occupancy_pause_seconds` away (15 s), ends after `occupancy_end_minutes` away (15 min). C-14 also has **Start session** / **End session** | Keeps today's `SessionTracker`; self time needs no new state machine |
| D17 | How comfort reminders are shown | A **reminder card** on the Console (not a toast: it is advice, not an error), with the reminder sound (`warning`, or `gentle` for elementary) when `buzzer_enabled`. One at a time, **Got it** dismisses, the cooldown applies. Reminders never leave the Pi | Reminders are the student's; only errors are toasts (D15) |
| D18 | Chair battery | Show the voltage the chair reports (`battery_mv`) as volts; **Low** below 3.4 V (initial, unmeasured, 21700 Li-ion). No percentage | The chair reports millivolts only; a percentage would invent a discharge curve |
| D19 | Chair firmware settings | `heartbeat_s`, `movement_batch_s`, `movement_enabled`, `radio_windows_enabled` are **not** in the Console for the MVP; they stay at the chair release defaults | The backend exposes no chair config route; `chair/` owns those values |
| D20 | Chair link in the health topic | `health` gains `chair_link` (`connected` / `not_reporting` / `disabled`): link state only, never occupancy | The Portal's desk health needs it; §9.1 forbids occupancy in `health` |
| D21 | Guardian asks for posture recalibration | `calibrate_posture` shows a card on the Console: "Mom asked you to recalibrate posture. Sit upright, then tap Start." It never runs by itself. Acks `done` when calibration finishes, `rejected` if dismissed or an assignment is running, `expired` after its TTL (10 min) | Calibration needs the student sitting upright. It no longer blanks posture (the desk classifies without it), and the student can calibrate during an assignment from the Console |
| D22 | Solo learner | Same Portal and Console. The account has no guardian: Family rules read **My rules**, Peek and Nudge are hidden, the window lock is **off** by default (a toggle in My rules), and "What my guardian sees" becomes **What's saved to my account** | §1 and §3.1 solo mode, with the fewest new screens |
| D23 | Demo and simulator in the Console | Release builds have no demo mode, scenario lab, PC camera lab or data-source switch. Development builds keep them under a **Developer** entry in Admin (C-12) | Spec decision: demo stuff is development-only and removed before release |
| D24 | History ranges | Console history (C-16) offers Last hour / Today / 7 days from `/api/history/buckets` and `/api/sessions`. Portal history (P-11) shows only assignment time plus the self-time scopes the student shares | Matches the sharing filter (§3.1, §9.1) |
| D25 | Evidence photos | Guardian turns photos on per kind in P-03 (`off_task`, `posture`; all off by default). Full frame, assignments only, one per episode, ≤ 20 per assignment. The Console shows each photo for a few seconds with **That's not right**; disputes show in P-08. Changes apply from the next assignment, not mid-assignment | Spec §6.7; full frames keep the demo simple (spec §8.3 lists the hardening) |
| D26 | Persona presets | Choosing **Asian Parent Mode** in P-03 flips a preset once: evidence photos on (both kinds), spot checks denser, buzzer on, Asian Parent nudge presets. Each rule stays editable; the persona chip reads **Custom** when one differs. Switching back to Supportive offers its preset the same way | Spec §7.3; one tap sets up the demo |
| D27 | The fictional cousin | Asian Parent Mode adds one line to P-08 and P-09: "*Cousin Bank* did 4 h 15 min this week" = the student's figure × 1.10–1.35 (stable per week). Small print: "Cousin is fictional. Comparison for fun." Name set in P-03 (`cousin_name`). Never on the Console | Spec §7.3; the stereotype's signature move, with no real child compared |
| D28 | Persona wording on the Console | The Student Console keeps the same calm wording in both personas. Only guardian-authored text (nudges, report narrative the student opens) carries the persona | The contrast is part of the joke and keeps the student UI usable |
| D29 | Assignment description | The guardian can add an optional description of what the finished work should look like (up to 500 characters; "Exercises 1–12 on page 47. Show your working."). The hand-in check reads it, so it can judge completeness against what was asked. On a redo it also gets the guardian's note from the previous decision. The student sees it on the Console (C-02, C-03). It lives in the cloud assignment row, **not** in the `assignments` Shadow (7 KB for 20 items); the desk fetches it from the device API (`GET /v1/devices/{thingId}/assignments/{id}/brief`) when an assignment arrives or is edited, and keeps it in its own storage. It can change only while the assignment is `SCHEDULED`. The **activity check never gets it**: an "expected activity" hint would bias the label that drives the buzzer | Fairness: the student sees what they are judged against. Shadow size. Keeps the activity check unbiased |

### 0.2 Screen inventory

**Student Console (Pi, local, works offline)**

| ID | Screen | Main content |
|---|---|---|
| C-00 | First-run setup | Welcome → set PIN (twice) → pairing code with countdown → "Paired with *household*" |
| C-01 | Home (self time) | Desk status, "Up next" assignments, self-time stats, posture coach. Empty state = self-time view |
| C-02 | Assignment detail | Title, kind, subject, window, expected minutes, hand-in methods, the guardian's description ("From your guardian", when there is one, D29), family rules that apply, **Start** |
| C-03 | Assignment running | Timer vs goal, live ledger bar, current verdict + tier, check indicator, lock banner, **Pause / Break / Finish or Hand in** |
| C-04 | Paused | "Sharing paused at hh:mm. Your guardian sees that you paused." **Resume** |
| C-05 | Hand-in: choose method | Allowed methods with evidence strength; default pre-selected; Cancel hand-in |
| C-06 | Hand-in: photo capture | Local preview with page outline, Capture, review (Retake / Use photo), Add page |
| C-07 | Hand-in: file upload | File picker (image, screenshot, PDF; ≤ 10 MB; first 5 pages checked) |
| C-08 | Hand-in: mark as done | Optional note and link; "This shows as self-reported" |
| C-09 | Hand-in status & result | Queued / uploading / checking / failed (Retry, Mark as done instead) / result + guardian decision |
| C-10 | What my guardian sees | Exact guardian view (sharing filter), active family rules, lock status, check history, evidence photos of this assignment (D25) |
| C-11 | Settings | Comfort settings, self sharing, guardian proposals inbox |
| C-12 | Admin | PIN entry, unlock for maintenance, pairing code, engine/device settings |
| C-13 | Study block finished | Summary (same rows as the guardian report), "finished early" when it applies |
| C-14 | My desk (live) | Posture now, chair (sitting time, still / moving, battery), room (temperature, humidity, noise, light estimate), Study conditions score, next break; **Start session / Take a break / End session**; reminder cards. Same screen during an assignment, below the assignment card |
| C-15 | Session summary | One self-time session: time at the desk, longest sitting, breaks, posture share, room averages and coverage, chair movement, score breakdown, short reflection |
| C-16 | My history | Session journal, charts (temperature, humidity, noise, posture share, sitting), reminders by hour, Export CSV. Private unless shared |
| C-17 | Desk & sensors | Smart Chair (link, last seen, battery, movement), DHT11, microphone, camera + posture model (FPS, tracker), pan servo, buzzer, cloud link, outbox, clock |
| C-18 | Camera setup | Home view, posture calibration, phone parking zone. Admin only; the preview stays on the Console |

Overlays on any Console screen: **check indicator** (checking / sent to cloud AI / guardian Peek), **nudge message**, **reminder card** (D17), **recalibration request** (D21), **enforcement alert**, **error toast** (D15), **clock-not-synced banner**, **desk-restarted notice**, **evidence photo notice** (D25).

**Guardian Portal (cloud)**

| ID | Screen | Main content |
|---|---|---|
| P-00 | Sign up / sign in | Cognito |
| P-01 | Household setup | Create household (name, timezone), add student (name, grade → age profile) |
| P-02 | Pair a desk | Instructions to open the Console, code entry, result |
| P-03 | Family rules | Persona picker (Supportive / **Asian Parent Mode**, applies a preset, D26), `enforcement_buzzer`, `spot_checks`, `ai_images`, `evidence_photos` (D25), `age_profile`, `cousin_name` (D27); comfort proposal; sync status |
| P-04 | Home | Desk card (online, current assignment, state, live verdict text), today's assignments, needs-review list |
| P-05 | New / edit assignment | Kind, title, subject, work type, window, expected minutes, hand-in methods + default, allow late, repeat, optional description of the finished work (D29) |
| P-06 | Assignments | List with state and sync status, filters, series for repeats |
| P-07 | Live assignment | Timer, ledger so far, activity timeline (text), **Peek**, **Nudge**, paused/offline banners, Cancel |
| P-08 | Assignment report | Ledger table, timeline with evidence photos (D25) and disputes, hand-in image + verdict + evidence strength, narrative, **Accept / Redo** |
| P-09 | Weekly report | Trends for the student; in Asian Parent Mode one fictional-cousin line (D27), never a real child |
| P-10 | Household & desk settings | Members, desk info, delete household data |
| P-11 | Desk conditions | Live room, posture and chair during an assignment; history charts for assignment time and shared self time; shared session reports; **Suggest a change** (comfort proposal) |
| P-12 | Desk health | Online, last seen, Pi temperature, outbox, clock sync, lock status, chair link (D20), versions; **Ask to recalibrate posture** (D21) |
| P-13 | Solo mode | The Portal for a learner without a guardian: My assignments, My rules, private reports (D22) |

---

## Flow 1 — Guardian setup

**Goal:** a guardian goes from nothing to a paired desk with a PIN, a student and family rules.
**Starts:** guardian has a new desk (Pi + chair) on the home Wi-Fi (D3).
**Ends:** Console shows "Paired with *household* · *student*"; Portal shows the desk online with family rules applied.

```mermaid
sequenceDiagram
  actor G as Guardian
  participant P as Portal
  participant C as Console (Pi)
  participant E as Desk edge
  participant CL as Cloud
  G->>P: Sign up, verify email (P-00)
  G->>P: Create household + add student (P-01)
  P->>CL: POST /v1/households, POST …/students
  G->>P: "Pair a desk" (P-02)
  P-->>G: Open the desk address (desk-name.local port 8000) on your Wi-Fi
  G->>C: Opens Console, first run (C-00)
  G->>C: Sets 6-digit PIN twice
  C->>E: store PIN hash (local only, D1)
  E->>CL: settings.reported.pairing {code_hash, expires_at} (D2)
  C-->>G: Shows code "K7Q2-M9XD" + 10:00 countdown
  G->>P: Enters code, picks the student
  P->>CL: POST …/devices/pair
  CL->>E: settings.desired {household, student, family defaults}
  E->>CL: reported (applied)
  C-->>G: "Paired with Wongsakul family · Ploy"
  P-->>G: Desk online, go to family rules (P-03)
  G->>P: Reviews rules, Save
  P->>CL: PATCH …/settings → settings Shadow desired
  CL->>E: delta
  E->>CL: reported → Portal "Applied on the desk"
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Guardian | Signs up with email + password, verifies email | Cognito user pool | P-00 |
| 2 | Guardian | Creates the household: name, timezone (default `Asia/Bangkok`) | `POST /v1/households` | P-01 |
| 3 | Guardian | Adds the student: display name, grade (P1–M3). Grade sets `age_profile` (`elementary` for P1–P6, `lower_secondary` for M1–M3) | `POST …/students` | P-01 |
| 4 | Guardian | Taps "Pair a desk". Portal shows how to open the Console | — | P-02 |
| 5 | Guardian | Opens the Console. An unpaired desk with no PIN shows the welcome screen | `GET /api/pairing` → `{paired: false, pin_set: false}` | C-00 |
| 6 | Guardian | Sets a 6-digit PIN, confirms it. Console explains: "Needed for pairing and maintenance. Keep it from your student." | PIN hash in SQLite (D1) | C-00 |
| 7 | Console | Shows the pairing code with a 10-minute countdown and "New code" | Code hash in `settings.reported.pairing` (D2) | C-00 |
| 8 | Guardian | Types the code into the Portal, chooses which student uses this desk | `POST …/devices/pair` | P-02 |
| 9 | Both | Console: "Paired with *household* · *student*". Portal: desk card online | Shadow desired → reported | C-00 → C-01, P-02 → P-03 |
| 10 | Guardian | Reviews family rules, pre-filled from the age profile (§8.2), and saves | `PATCH …/settings`; "Waiting for desk" → "Applied" | P-03 |
| 11 | Student (later) | Sees the rules on "What my guardian sees" | `GET /api/family-rules` | C-10 |

**Family rules screen (P-03), defaults:**

| Rule | Shown as | Default |
|---|---|---|
| `enforcement_buzzer` | "Buzz when phone use or head-down is confirmed twice" | Off for elementary, on for lower secondary (proposal) |
| `spot_checks` | "Random checks during assignments": Off / Normal / Frequent | Normal (Asian Parent Mode: Frequent) |
| `ai_images` | "Send a photo from the desk camera (the whole view, your face included, never stored) to cloud AI when the desk can't decide" | On; off means those checks become *unverified* |
| `age_profile` | "Elementary / Lower secondary" | From grade |
| `report_persona` | "Supportive / Asian Parent Mode", shown first, as two cards; choosing one applies its preset to the rules below (D26) | Supportive |
| `evidence_photos` | "Photos of off-task moments" / "Photos of posture warnings" (D25) | Off / off (Asian Parent Mode: on / on) |
| `cousin_name` | "Your child's cousin (fictional)", only in Asian Parent Mode | "your cousin" |

**Branches and errors**

| Case | What happens | Screen |
|---|---|---|
| Code expired | Portal: "That code expired. Tap *New code* on the desk." | P-02, C-00 |
| Code wrong | Portal: "No desk with that code. Check the letters on the desk screen." 5 tries per 10 min | P-02 |
| Desk already paired to another household | Console shows a PIN prompt, not a code (§9.5). Unpairing needs the PIN, then the old household loses the desk | C-12 |
| Desk offline during pairing | Portal waits up to 2 min: "Waiting for the desk to confirm", then "The desk didn't answer. Check that it's online." | P-02 |
| Pairing later (new code) | Console → Admin → PIN → "Show pairing code" | C-12 |
| PIN mismatch while setting | "PINs don't match" inline | C-00 |
| Second guardian | Invite from P-10 (`POST …/invites`); they skip pairing | P-10 |

**Solo learner variant:** the learner makes their own account and household, picks "I'm studying on my own" (`age_profile = solo`), and does the same pairing. There are no family rules to accept; the window lock is optional; reports are private. Not otherwise covered here.

**Screens:** P-00, P-01, P-02, P-03, P-10 · C-00, C-01, C-10, C-12

---

## Flow 2 — Guardian creates an assignment

**Goal:** the guardian sets a study block or homework that the desk enforces, even offline.
**Starts:** paired desk, family rules applied.
**Ends:** assignment `SCHEDULED` on the desk; Portal sync status `synced`.

```mermaid
flowchart TD
  A[P-04 Home: New assignment] --> B{Kind}
  B -->|Study block| C[Title, subject, window, expected minutes,<br/>optional description]
  B -->|Homework| D[Title, subject, work type, window,<br/>expected minutes, hand-in methods + default, allow late,<br/>optional description]
  C --> R[Repeat? days + until]
  D --> R
  R --> V{Valid?}
  V -->|no| E[Inline errors] --> B
  V -->|yes| S[POST /v1/assignments]
  S --> W{Starts within 24 h?}
  W -->|no| L["Status: Syncs to the desk 24 h before (D7)"]
  W -->|yes| Q[assignments Shadow desired]
  L -.-> Q
  Q --> O{Desk online?}
  O -->|no| X["Status: Waiting for desk · Desk offline since hh:mm"]
  O -->|yes| Y[Edge applies, reports SCHEDULED]
  X -.reconnect.-> Y
  Y --> Z[Status: Synced · Console shows it under Up next, badge New]
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Guardian | Taps "New assignment" | — | P-04 → P-05 |
| 2 | Guardian | Chooses **Study block** or **Homework** | `kind` | P-05 |
| 3 | Guardian | Title, subject (math, science, Thai, English, social studies, other, or custom) | `title`, `subject` | P-05 |
| 4 | Guardian (homework) | Work type: Paper / Screen / Mixed. Sets the default hand-in methods (`paper` → photo; `screen` → file; `mixed` → photo + file) | `work_type`, `handin_methods` | P-05 |
| 5 | Guardian | Window: "Can start from" and "Due by", in the household timezone. Expected minutes pre-filled from the age profile (20–30 elementary, 45 lower secondary) | `start_after`, `due_by`, `expected_minutes` | P-05 |
| 6 | Guardian (homework) | Hand-in methods (any of Photo, File, Mark as done), shown with evidence strength; picks the default; "Allow late hand-in" | `handin_methods`, `handin_default`, `allow_late` | P-05 |
| 6a | Guardian | Optionally answers "What should the finished work look like?" (up to 500 characters). "The hand-in check and your student see this." Can be changed until the assignment starts | `description` (cloud row only, D29) | P-05 |
| 7 | Guardian | Repeat: none, or weekdays + end date | `repeat` | P-05 |
| 8 | Guardian | Reviews a one-line summary ("Homework · Math worksheet 4.2 · Mon 17:00–20:00 · 45 min · photo or done") and saves | `POST /v1/assignments` | P-05 |
| 9 | Portal | Shows the new item with its sync status | `GET /v1/assignments` (`waiting_for_desk` / `synced`, D7) | P-06 |
| 10 | Student | Sees it under "Up next" with a **New** badge; opening it marks it seen. If the guardian wrote a description it shows under the title as "From your guardian" once the desk has fetched it | `POST /api/assignments/{id}/seen`; Shadow `reported.seen`; device API `…/assignments/{id}/brief` (D29) | C-01 → C-02 |
| 11 | Guardian | Sees "Seen by *student* at hh:mm" | Shadow `reported.seen` | P-06 |

**Validation**

| Rule | Message |
|---|---|
| `due_by` after `start_after` | "Due time must be after the start time." |
| `due_by` in the future | "This due time has already passed." |
| Homework has at least one hand-in method | "Pick at least one way to hand in." |
| `handin_default` is one of the methods | Default list only offers chosen methods |
| Window overlaps another assignment on the same desk | Warning only: "Overlaps *Science reading*. The desk starts whichever is due first." (§3.2) |
| `expected_minutes` longer than the window | "45 min doesn't fit between 19:30 and 20:00." |

**Edit and cancel**

- **Edit** is available only while `SCHEDULED` (D6). An edit returns the sync status to "Waiting for desk".
- **Cancel** works from `SCHEDULED`, `ACTIVE`, `PAUSED`, `OVERDUE` (`DELETE /v1/assignments/{id}` → Shadow `cancelled`). Confirmation: "Cancel *Math worksheet 4.2*? If it's running, the desk stops tracking now." See D14.
- **Repeats:** editing or cancelling asks "This one / This and following".

**Screens:** P-04, P-05, P-06 · C-01, C-02

---

## Flow 3 — Student does a study block

**Goal:** the student completes a study block and sees exactly what the guardian will see.
**Starts:** a `SCHEDULED` study block is on the desk.
**Ends:** `FINISHED`; C-13 summary; window summary published (§6.5).

```mermaid
stateDiagram-v2
  [*] --> SCHEDULED
  SCHEDULED --> ACTIVE: Start (C-02) / auto-start on sit-down in window
  ACTIVE --> PAUSED: Pause sharing
  PAUSED --> ACTIVE: Resume
  ACTIVE --> ACTIVE: Break / Finish break (D4)
  ACTIVE --> FINISHED: Finish (early or at goal) / due_by
  PAUSED --> FINISHED: due_by
  SCHEDULED --> OVERDUE: due_by, never started
  ACTIVE --> CANCELLED: guardian
  PAUSED --> CANCELLED: guardian
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Student | Home shows "Up next: Read for 30 min · from 19:00 · due 20:30" | `GET /api/assignments` | C-01 |
| 2a | Student | Opens it, reads what will be checked ("Random checks: on · Cloud AI photos: on · Buzzer: on") and taps **Start**. Start works any time before `due_by` | `POST …/start` (409 if another is active) | C-02 → C-03 |
| 2b | Desk | Or: the student sits down inside `[start_after, due_by]` with the clock synced → auto-start. Console: "Started *Read for 30 min* when you sat down." If several are scheduled, the one due first starts | Chair occupancy + presence | C-03 |
| 3 | Console | Running screen: big timer "12:40 of 30:00", lock banner "Assignment running · checks on · settings locked", live ledger bar (On task / Screen / Off task / Break / Unverified), current verdict ("Reading · checked on desk 19:12") | `GET …/ledger`, `/api/live` | C-03 |
| 4 | Desk | A check runs: indicator "Checking…"; if escalated, "Sent to cloud AI (desk area only)". Verdict text appears; never an image | `GET /api/activity/current` | C-03 overlay |
| 5 | Student | **Break**: "On break · 3:12". Getting up from the chair also counts as break automatically | `POST /api/control {action: break}` (D4) | C-03 |
| 6 | Student | **Pause sharing**: confirmation "Your guardian will see that you paused at 19:20." → paused screen; reminders continue; no checks | `POST …/pause` | C-04 |
| 7 | Student | **Resume** | `POST …/resume` | C-04 → C-03 |
| 8 | Console | At 30 of 30 min: "Goal reached · 30 of 30 min" with **Finish** highlighted. Tracking continues if they keep going (D5) | — | C-03 |
| 9 | Student | **Finish**. Before the goal: "Finish early? 22 of 30 min. Your guardian sees *finished early*." | `POST …/finish` | C-03 → C-13 |
| 10 | Console | Summary: same rows as the guardian report (on task, screen, off task, break, unverified with reasons, paused, phone parked) | Window summary (§6.5) | C-13 |
| 11 | Desk | Lock releases; back to self time | — | C-01 |

**During the block**

| Event | Console | Portal |
|---|---|---|
| Guardian **Nudge** | Chirp + toast: "Message from Mom: *Keep going, 10 more minutes!*" (persona sets preset wording) | Ack `done` |
| Guardian **Peek** | Indicator: "Your guardian asked for a check" → verdict text | Verdict text with time |
| Confirmed phone use (two checks agree, `enforcement_buzzer` on) | 3 beeps + "Phone use seen twice. Put the phone in the parking spot." | Off-task episode in the timeline |
| Posture / break / noise reminder | Student's own reminders (`gentle` for elementary, `warning` otherwise) | Not sent |
| Student tries a locked setting | "Can't change this during an assignment. The attempt is recorded." (§3.3) | Report row: "A setting change was blocked" |
| `due_by` passes while running | "Time's up · *Read for 30 min* finished at 20:30" | `FINISHED` |

**Chair and sensors during the block**

| Source | What it does | Where it shows |
|---|---|---|
| Chair occupancy | Sitting down in the window auto-starts (2b). Getting up for more than 15 s counts as **Break** until they sit again. A long absence does not end the block; only Finish or `due_by` does | C-03 ledger; P-07 timeline "Left the desk 19:14–19:18" |
| Chair movement | Movement episodes feed T3 (restless + noisy) checks and the report's movement row | Report "Moving 6 min in 9 episodes" |
| Camera posture | Posture reminders as in self time; `LEAN_FORWARD` ≥ 8 s opens a T1 check; posture is `UNKNOWN` while the camera turns | C-03 posture chip; report "61 % good" |
| DHT11, microphone | Room readings stream to the live view; noise spikes feed T3 | C-14 below the assignment card; P-07 / P-11 "Room 29.6 °C · noise −36 dBFS (relative)" |
| Missing sensor | Never 0: the row says "No reading" and the ledger reason names it (6.7) | Both |

**Elementary wording (age profile):** the running screen uses icons and one short line per state ("Reading ✓", "On break", "Paused"); buttons read "Stop for now" (Pause) and "I'm done" (Finish). Thresholds and data don't change.

**Screens:** C-01, C-02, C-03, C-04, C-13, C-10

---

## Flow 4 — Student hands in homework

**Goal:** the student hands in work with the strongest method allowed, and recovers from upload failures.
**Starts:** a homework assignment is `ACTIVE`, `PAUSED`, or `OVERDUE` with `allow_late`.
**Ends:** `SUBMITTED`, with the verdict on the Console and the Portal.

```mermaid
flowchart TD
  A["C-03 Running: Hand in"] --> P["HANDIN_PENDING · ledger stops (D8)"]
  P --> M{"C-05 Choose method<br/>(allowed ones only)"}
  M -->|Photo| PH["C-06 Capture mode<br/>camera to home, local preview"]
  M -->|File| FI["C-07 Pick file ≤ 10 MB"]
  M -->|Mark as done| MD["C-08 Note / link"]
  M -->|Cancel hand-in| BACK["ACTIVE · ledger resumes"]
  PH --> F{"Face in crop?"}
  F -->|yes| PH2["Move the page into the frame"] --> PH
  F -->|no| RV["Review: Retake / Use photo / Add page (≤ 5)"]
  RV --> UP
  FI --> UP["Upload: POST …/handins → presigned PUT → submit"]
  MD --> DONE["Published immediately · SELF_REPORTED"]
  UP --> NET{"Online?"}
  NET -->|no| QU["Queued on the desk · retries automatically"] -.-> UP
  NET -->|yes| CK["Checking (hand-in Lambda + Gemini)"]
  CK --> OK{"Result?"}
  OK -->|verdict| SUB["SUBMITTED · C-09 shows verdict"]
  OK -->|upload failed / model unavailable| ER["C-09 Error: Retry · Mark as done instead (if allowed)"]
  ER -->|Retry| UP
  ER -->|Mark as done| MD
  DONE --> SUB
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Student | On the running screen, taps **Hand in** | State → `HANDIN_PENDING`; ledger stops (D8) | C-03 |
| 2 | Student | Chooses a method. Each shows its evidence strength: **Photo at the desk** (AI-checked, taken live), **Upload a file** (AI-checked, could be made anywhere), **Mark as done** (self-reported, no AI check). The assignment's default is pre-selected | — | C-05 |
| 3P | Student | **Photo:** the camera turns to its home position and the Console shows a local-only preview with the detected page outline. "Hold the page flat in the box." Taps **Capture** | `POST …/handin/capture`, `GET …/handin/preview.jpg` | C-06 |
| 4P | Student | Reviews the exact cropped image: **Retake**, **Use photo**, or **Add another page** (up to 5, D9) | Face check rejects crops with a face | C-06 |
| 5P | Student | Confirms | `POST …/handin/photo` | C-06 → C-09 |
| 3F | Student | **File:** on a laptop or phone browser on the same Wi-Fi, picks an image, screenshot or PDF. "Up to 10 MB. The first 5 pages are checked." | `POST …/handin/file` (streaming) | C-07 → C-09 |
| 3D | Student | **Mark as done:** optional note and link. "Your guardian sees this as self-reported." | `POST …/handin/done` | C-08 → C-09 |
| 5a | Cloud | The check compares the pages with the assignment's description, if there is one. On a redo it also gets the guardian's note from the last decision and looks for those points (D29) | Hand-in Lambda | — |
| 6 | Console | Progress: Queued (offline) → Uploading 62 % → Checking → Done | `GET …/handin`; Device API §9.2 | C-09 |
| 7 | Console | Result: the image or file, "Mostly complete · matches math · AI-checked photo", evidence line ("Questions 11–12 look blank"), "Waiting for your guardian" | `handin/result` → `SUBMITTED` | C-09 |
| 8 | Student (later) | Sees the guardian's decision: **Accepted** or **Redo by Tue 20:00** with the guardian's note (D10) | Shadow `decisions` | C-09, C-01 |

**Branches and errors**

| Case | What happens | Screen |
|---|---|---|
| Backs out before confirming | "Cancel hand-in? You'll go back to the assignment." → `ACTIVE`, ledger resumes | C-05/C-06 → C-03 |
| No page found in preview | "Can't find the page. Move it into the box and avoid shadows." Capture stays enabled with a full-frame-below-shoulders fallback crop | C-06 |
| Face in the crop | "Move the page into the frame." (§6.4 step 4); nothing is kept | C-06 |
| File too big / wrong type | "This file is 14 MB. The limit is 10 MB." / "Use an image or a PDF." Nothing uploads | C-07 |
| Desk offline | "Saved on the desk. It uploads when the internet is back." Assignment stays `HANDIN_PENDING`; the copy is deleted after upload | C-09 |
| Upload failed | "Upload failed. Check the Wi-Fi and try again." **Retry**, and **Mark as done instead** if allowed | C-09 |
| Hand-in check unavailable | "The checker isn't available right now." **Retry** / **Mark as done instead** | C-09 |
| Late hand-in | `OVERDUE` + `allow_late`: Home shows "Overdue · hand in late". The result is tagged **Late** for both sides | C-01 → C-05 |
| Late not allowed | `OVERDUE`: "This was due at 20:00. Ask your guardian for a new time." No Hand in button | C-02 |
| Reuse suspected | Result notes "Looks like an earlier hand-in (weak signal)" on both sides; the guardian decides | C-09, P-08 |
| Pressing Hand in while `PAUSED` | Allowed (§3.2); same flow | C-04 → C-05 |

**Screens:** C-03, C-05, C-06, C-07, C-08, C-09, C-01, C-02

---

## Flow 5 — Guardian follows along and reviews

**Goal:** the guardian checks in during an assignment without a camera feed, then reviews the result.
**Starts:** an assignment is `ACTIVE` or `PAUSED`, or has closed.
**Ends:** homework `ACCEPTED` or back to `SCHEDULED` (Redo); a study block report is read.

```mermaid
sequenceDiagram
  actor G as Guardian
  participant P as Portal
  participant CL as Cloud
  participant E as Desk edge
  actor S as Student
  G->>P: Home → desk card "Math worksheet 4.2 · running 18 min" (P-04)
  P->>CL: GET …/status + live topics over WSS
  G->>P: Open live view (P-07)
  G->>P: Peek
  P->>CL: POST …/cmd {capture_now}
  CL->>E: cmd (TTL 30 s)
  E-->>S: "Your guardian asked for a check"
  E->>CL: activity verdict (cmd_id) + cmd/ack done
  CL-->>P: "Writing · checked on desk · 18:12"
  G->>P: Nudge "Keep going!"
  P->>CL: POST …/cmd {nudge}
  CL->>E: cmd → chirp + message
  E->>CL: cmd/ack done
  Note over E: Student hands in → SUBMITTED
  P-->>G: Needs review: Math worksheet 4.2
  G->>P: Open report (P-08)
  G->>P: Accept / Redo (new due_by, note)
  P->>CL: POST /v1/handins/{id}/decision
  CL->>E: assignments Shadow decisions
  E->>CL: reported ACCEPTED / SCHEDULED
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Guardian | Home: desk card with online status, the running assignment, its state and the latest verdict text; "Needs review" list; today's assignments | `GET …/status`, `GET /v1/assignments` | P-04 |
| 2 | Guardian | Live view: timer vs goal, ledger so far, activity timeline as text rows ("18:04 Phone in use · confirmed", "18:07 Writing"), posture and room summary | Live topics `parentsense/v1/live/{householdId}/…` | P-07 |
| 3 | Guardian | **Peek** (6 per hour; unlimited in Asian Parent Mode): button shows "Checking…" then the verdict text. Never an image | `POST …/cmd {capture_now}`, `GET /v1/cmd/{cmdId}` | P-07 |
| 4 | Guardian | **Nudge** (3 per hour): preset messages in the household persona, or custom (≤ 80 chars) | `POST …/cmd {nudge}` | P-07 |
| 5 | Portal | Shows the reply for each command (table below) | `cmd/ack` | P-07 |
| 6 | Guardian | After close, opens the report: ledger rows with minutes and reasons, timeline, hand-in image/file with the verdict and its evidence strength, narrative in the chosen persona | `GET …/report`, `GET /v1/handins/{id}` | P-08 |
| 7 | Guardian | **Accept**, or **Redo** with a new due time and an optional note (D10) | `POST /v1/handins/{id}/decision` | P-08 |
| 8 | Portal | "Waiting for desk" until the edge reports `ACCEPTED` or `SCHEDULED` (`redo_count + 1`) | Shadow | P-08, P-06 |
| 9 | Guardian | Weekly: trends per student (verified minutes, hand-ins on time, phone parked share). No rankings; Asian Parent Mode adds the fictional cousin line (D27) | `GET /v1/students/{id}/weekly` | P-09 |

**Command replies (§7.4, D11)**

| Ack | Portal shows |
|---|---|
| `done` | Peek: verdict text. Nudge: "Delivered 18:12" |
| `expired` | "The desk didn't get it in time. Try again." |
| `not_in_assignment` | "No assignment is running, so checks and nudges are off." |
| `rate_limited` | "You've used 3 nudges this hour. Next one at 18:40." |
| `rejected` | "Paused by the student, so no check." (D11) or the edge's reason |
| *(no ack in 30 s)* `device_offline` | "Desk offline since 18:02." |

**Other guardian actions**

| Action | Flow |
|---|---|
| Change family rules | P-03 → Save → "Waiting for desk" → "Applied". Rules are read-only *on the Pi*, but Portal changes apply as soon as the edge receives them, even mid-assignment. The Console shows "Your guardian changed *Random checks* to off at 18:20" and C-10 updates |
| Propose a comfort setting | P-03 "Suggest a setting" (e.g. break every 45 min) → student inbox C-11 → Accept / Decline → Portal shows the reply |
| Cancel a running assignment | P-07 → Cancel → confirm → D14 |
| Sharing paused | P-07 banner: "Paused at 18:20 by the student". Paused minutes appear in the report |

**Study block report:** same rows without the hand-in, plus "Finished at 45 of 45 min" or "Finished early (32 of 45 min)". No Accept / Redo (`FINISHED` is terminal).

**Screens:** P-04, P-06, P-07, P-08, P-09, P-03 · C-03, C-09, C-10, C-11

---

## Flow 6 — Edge cases

### 6.1 Desk offline mid-assignment (Wi-Fi drops)

| Side | Behaviour |
|---|---|
| Desk | Keeps running the assignment, ledger, checks and buzzer. Tier-3 checks become `UNCLEAR` (`ai_unavailable`); tier 2 still works. Messages queue in the outbox |
| Console | Small status chip "Offline · saving on the desk". Nothing else changes |
| Portal | Desk card and live view: "Desk offline since 18:02". Peek / Nudge show `device_offline`. Timeline stops at the last message |
| Reconnect | Outbox replays (order-independent ingest, §9.1). Portal fills in the gap and shows "Back online 18:15" |

### 6.2 Desk rebooted or lost power mid-assignment

1. On restart the `AssignmentManager` finds an assignment that was `ACTIVE` / `PAUSED` at the last checkpoint (≤ 10 s old).
2. It writes an **Offline** run from the checkpoint to now and resumes in the saved state (§6.2).
3. Console: "The desk restarted. 4 min were counted as offline." The assignment screen opens again.
4. Report: "Offline 4 min (desk restarted 18:31)".
5. If `due_by` passed while it was down, the edge applies the transition on restart (`FINISHED` for a study block, `OVERDUE` for homework) and reports it.

### 6.3 `due_by` passes while the desk is offline

- Portal shows **"Overdue (desk offline)"** provisionally (§3.2).
- When the edge reports, its state replaces the provisional one (it may say `SUBMITTED` if the student handed in offline and the hand-in was queued).

### 6.4 Clock not synced

| Where | Shown |
|---|---|
| Console banner | "Auto-start is paused until the desk's clock syncs. You can still press Start." |
| Console and Portal times | Marked "≈" with a tooltip "Desk clock not synced; times are approximate" (`clock_unsynced`) |
| Behaviour | Manual Start works; auto-start and `due_by` enforcement wait for sync. Durations stay correct (monotonic clock) |
| After sync | Banner clears; a pending `due_by` is enforced right away |

### 6.5 A setting change is blocked

1. During `ACTIVE` / `PAUSED` / `HANDIN_PENDING`, someone tries to switch mode, vision source, preview or an engine setting.
2. The local API returns **423**; the Console shows "Can't change this during an assignment. The attempt is recorded."
3. The ledger records `lock_violation`; the report shows "A setting change was blocked at 18:12".
4. **Admin unlock:** C-12 → PIN → "Unlocking stops verification for the rest of *Math worksheet 4.2*." Confirm → logged; the rest of the window is unverified `lock_violation` (D12). Wrong PIN 5 times → 5-minute wait.

### 6.6 AI unavailable or out of budget

| Case | Console | Report |
|---|---|---|
| `ai_images` off | Check indicator never says "Sent to cloud AI"; undecided checks show "Couldn't tell · counted as unverified" | Unverified: `unclear` |
| Daily budget used up | "Cloud checks are used up for today. Desk-only checks continue." | Unverified: `budget_exhausted` |
| Vision API down / offline | "Cloud check unavailable. Counted as unverified." | Unverified: `ai_unavailable` |
| Hand-in checker down | C-09 error with Retry / Mark as done instead (Flow 4) | Hand-in pending until retried |
| Report narrative model down | — | Template narrative; numbers unchanged (§7.3) |

### 6.7 Other tamper and sensor reasons

These show as unverified rows with a reason, never as accusations:

| Reason | Console hint while it happens | Report wording |
|---|---|---|
| `camera_dark` | "The camera can't see. Check the light or the lens." | "Camera too dark" |
| `no_person_seen` | "The chair is taken but the camera sees nobody." | "Chair occupied, nobody in view" |
| `camera_moving` | — (short) | "Camera was turning" |
| `chair_unavailable` | "Chair not connected" chip | "Chair not reporting" |
| `model_unknown`, `sensors_stale` | — | "Posture unclear" / "Sensors not reporting" |
| `no_check` | — | "No check covered this time" |

### 6.8 Chair and desk sensors

| Case | Console (C-14 / C-17) | Portal (P-12) | Effect |
|---|---|---|---|
| Chair not set up (`CHAIR_ENABLED` off) | Chair tile: "No chair connected." Presence uses the camera alone | Chair link `disabled` | Auto-start needs a confident camera person |
| Chair link down (`bridge_offline`, `unreachable`, `error`) | Chair tile "Chair not reporting since 18:02" + the adapter's hint in C-17; toast once when it drops | Chair link `not_reporting` | Ledger reason `chair_unavailable`; camera presence takes over |
| Chair vacant and silent | Normal: the chair sleeps while nobody sits. Tile reads "Empty" | — | Not an error |
| Chair battery low (D18) | Tile badge "Battery low · 3.38 V". C-17 says "Charge the chair battery" | — | No effect on data until it stops reporting |
| Movement batches lost | C-17 "4 movement batches lost today" | — | Movement row marked partial |
| DHT11 no reading | Temperature and humidity tiles say "No reading"; score shows the coverage it had | Room row "No reading" | Missing data is never 0 |
| Microphone unavailable | Noise tile "No reading"; T3 checks don't open | Same | — |
| Camera unavailable or covered | Posture tile "Camera off" / "Too dark"; light estimate hidden | Posture row "No reading" | Ledger reason `camera_dark` / `sensors_stale` |
| Camera turning (pan) | Posture "Waiting for the camera to settle"; light estimate hidden | — | Posture `UNKNOWN`, reason `camera_moving` |
| Pan servo not working | C-17 "Pan tracking off"; camera stays at its home view | — | Fewer frames with the student centred |
| Pi running hot | C-17 "Desk is warm (71 °C). Checks may slow down." | P-12 Pi temperature | Unmeasured threshold; display only |

### 6.9 Empty and first-use states

| Where | Empty state |
|---|---|
| Console home, no assignments | Self-time view: "No assignments right now. This time is yours." + posture coach and own stats |
| Portal home, no assignments | "No assignments yet." + **Create assignment** |
| Portal, no desk paired | "Pair your desk to get started." + **Pair a desk** |
| Report with no hand-in yet | "Not handed in yet." with state |

---

## Flow 7 — Student uses the desk in self time

**Goal:** outside assignments, the desk is the student's own study coach: posture, breaks, a comfortable room, and their own history.
**Starts:** no assignment is running.
**Ends:** the session ends and the student sees their summary (C-15).

```mermaid
stateDiagram-v2
  [*] --> NoSession
  NoSession --> ACTIVE: sits down (auto_session) / Start session
  ACTIVE --> PAUSED: away 15 s
  PAUSED --> ACTIVE: back in the chair
  ACTIVE --> BREAK: Take a break / break reminder accepted
  BREAK --> ACTIVE: Finish break / sits down
  PAUSED --> Ended: away 15 min
  ACTIVE --> Ended: End session
  Ended --> [*]
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Student | Sits down. "Session started · 16:05". No checks run; the guardian sees only "Desk online" | Chair occupancy → `SessionTracker` (D16) | C-14 |
| 2 | Console | **My desk**: posture now ("Good · 92 %"), chair ("Sitting 32 min · still"), room ("28.4 °C · 61 % · noise −38 dBFS (relative) · light ≈ 320 lx, estimate"), Study conditions score with what lowered it, next break in 13 min | `/api/live`, `/api/state` | C-14 |
| 3 | Desk | Slouching for 30 s → reminder card "Sit back. You've been slouching for 30 s." + sound. **Got it** dismisses; cooldown applies | `POSTURE_WARNING` | C-14 overlay |
| 4 | Desk | Other reminders the same way: break due (45 min), eye break while on a screen (20 min), noise above the threshold, room warm (≥ 30 °C) or humid | Rule engine (§8.2 comfort) | C-14 overlay |
| 5 | Student | **Take a break** → "On break · 2:00". Standing up also pauses the session | `POST /api/control {break}` | C-14 |
| 6 | Student | **Check now** (only if they turned on self checks in Settings): a check runs for them only | T5 on demand | C-14 |
| 7 | Student | Leaves; after 15 min away the session ends. Or **End session** | Session end | C-15 |
| 8 | Console | Summary: 1 h 12 min at the desk, longest sitting 48 min, 2 breaks, posture 74 % good (coverage 91 %), room 28.6 °C / 60 % / noise −37 dBFS, 11 movement episodes, score 78 with its four parts | `GET /api/sessions/{id}` | C-15 |
| 9 | Student | **My history**: sessions this week, charts, reminders by hour, Export CSV | `/api/sessions`, `/api/history/buckets`, `/api/events`, `/api/export` | C-16 |
| 10 | Student | Changes comfort settings (break every 30 min, quieter sound) | `PATCH /api/settings` (comfort) | C-11 |

**Rules for values on these screens**

- Missing data is never 0: a tile with no reading says "No reading", and a summary row says how much of the time it covered.
- Noise is uncalibrated dBFS (≤ 0), always labelled "relative".
- Light is the camera's estimate, labelled "≈ … lx, estimate", and hidden while the camera turns.
- Posture shows one of the six labels. While the camera turns or confidence is low it reads "Not sure right now", never a warning.
- Simulated values exist only in development builds (D23).

**Screens:** C-01, C-14, C-15, C-16, C-11

---

## Flow 8 — Chair, sensors and camera

**Goal:** anyone at the desk can see whether each part works, and the guardian can fix the camera setup.
**Starts:** first-run setup is done (Flow 1).
**Ends:** every part reports, posture is calibrated, and the phone parking zone is set.

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Student or guardian | **Desk & sensors**: one row per part with a status word and its latest value: Smart Chair "Connected · seen 16:02 · battery 3.92 V", DHT11 "28.4 °C · 61 %", Microphone "−38 dBFS", Camera "Posture model *mediapipe* · 14 FPS · centred", Pan servo "Tracking", Buzzer "On", Cloud "Connected · 0 queued", Clock "Synced" | `/api/state` (`hardware`, `chair`, health) | C-17 |
| 2 | Console | A part that isn't working shows why, in words, with the adapter's hint: "Chair not reporting since 18:02. The chair bridge is offline: check that it is running on the Pi." | Chair adapter status (6.8) | C-17 |
| 3 | Guardian | Opens **Camera setup** with the PIN | `POST /api/admin/unlock` | C-12 → C-18 |
| 4 | Guardian | **Home view**: points the camera at the desk; "Use this view" | `POST /api/vision/view` | C-18 |
| 5 | Student | **Calibrate posture**: "Sit upright and look at your work. Hold still for 5 s." Progress, then "Calibrated · 16:20" | `POST /api/vision/calibrate` | C-18 |
| 6 | Guardian | **Phone parking zone**: drags a box over the spot where the phone should sit. "Saved. Phone parked is checked only while the camera is at home" | Calibration store | C-18 |
| 7 | Guardian (remote) | Portal **Desk health**: online, Pi temperature, outbox, clock, lock, chair link, versions. **Ask to recalibrate posture** | `GET /v1/devices/{id}/status`, `cmd calibrate_posture` (D21) | P-12 |
| 8 | Student | Console card: "Mom asked you to recalibrate posture. Sit upright, then tap Start." Start runs step 5; Not now acks `rejected` | `cmd/ack` | C-14 overlay → C-18 |

During an assignment, C-17 is read-only and C-18 is locked (§3.3). The preview never leaves the Console.

**Screens:** C-17, C-18, C-12, P-12

---

## Flow 9 — Sharing self time and following desk conditions *(not built)*

> **Not built / out of scope:** Self-time sharing and P-11 Desk conditions are not implemented. The Settings self-sharing card was removed and cloud ingest rejects self-time messages.

**Goal:** the student chooses what self-time data the guardian sees; the guardian sees room and posture conditions without a camera image.
**Starts:** a paired desk.
**Ends:** the guardian sees conditions for assignment time and for the shared scopes, and may suggest a comfort change.

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Student | Settings → **Share during self time**: Room temperature and noise · Posture and chair · Session summaries. Each switch says exactly what goes up | `PATCH /api/self-sharing` → `settings` reported | C-11 |
| 2 | Student | "What my guardian sees" updates at once to match | `GET /api/guardian-view` | C-10 |
| 3 | Guardian | **Desk conditions**: during an assignment, live room, posture and chair ("Sitting 23 min · moving now"); history charts by day for assignment time; self-time charts only for shared scopes, otherwise "Ploy keeps this private" | `GET /v1/devices/{id}/history`, live republish | P-11 |
| 4 | Guardian | Shared session summaries: date, time at the desk, posture share, room averages, score. No timeline of self time | `session` topic | P-11 |
| 5 | Guardian | **Suggest a change**: "Break every 45 min". Shows "Waiting for Ploy" | `PATCH …/settings` (comfort proposal) | P-11 / P-03 |
| 6 | Student | Accepts or declines in Settings; the guardian sees the answer | `POST /api/proposals/{id}/decision` | C-11 → P-11 |
| 7 | Student | Turns a scope off: new data stops at once; data already sent stays until the household data is deleted | Sharing filter | C-11 |

**Screens:** C-11, C-10, P-11, P-03

---

## Flow 10 — Solo learner

**Goal:** a learner with no guardian uses the same desk to set their own assignments and see their own reports.
**Starts:** sign-up with "I'm studying on my own" (P-01).
**Ends:** the learner runs and reviews their own assignments.

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Learner | Signs up, ticks "I'm studying on my own", pairs the desk as in Flow 1 (the PIN is still set on the Console) | `age_profile = solo` | P-00 → P-02 |
| 2 | Learner | Portal home reads "Your desk"; assignments are created the same way (Flow 2) | Same API | P-13, P-05 |
| 3 | Learner | **My rules**: random checks, cloud AI desk photos, buzzer, and **Lock the desk during assignments** (off by default, D22) | `settings` Shadow | P-13 |
| 4 | Learner | Runs the assignment on the Console. No Peek or Nudge exist; the transparency screen reads "What's saved to my account" | — | C-03, C-10 |
| 5 | Learner | Reviews their own report. Homework has no Accept / Redo: the hand-in is marked done when the check returns | — | P-08 (solo variant) |

**Screens:** P-13, P-05, P-08, C-03, C-10

---

## Flow 11 — Evidence photos

**Goal:** the guardian can see what an off-task or posture verdict was based on, and the student can point out a mistake.
**Starts:** the guardian turns on a photo kind in Family rules (P-03).
**Ends:** the photos appear in the report with any disputes.

```mermaid
sequenceDiagram
  participant G as Guardian (Portal)
  participant E as Edge (Pi)
  participant S as Student (Console)
  G->>E: evidence_photos.off_task = true (settings Shadow)
  E->>S: "Photos of off-task moments start with your next assignment" (C-10)
  S->>E: Start assignment
  E->>E: PHONE_IN_USE episode confirmed → save frame
  E->>S: Evidence notice (photo, "That's not right")
  S-->>E: Dispute (optional)
  E->>G: Upload via presigned S3 PUT; metadata + dispute
  G->>G: Report P-08: timeline photo, dispute note
```

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Guardian | In Family rules, turns on **Photos of off-task moments** and/or **Photos of posture warnings**. Help text: "A photo from the desk camera is saved when it happens. Ploy sees each photo." | `settings` Shadow `evidence_photos` | P-03 |
| 2 | Student | Console shows "Your guardian turned on photos of off-task moments. They start with your next assignment." C-10 lists the active kinds | Applied at the next Start, not mid-assignment | C-01, C-10 |
| 3 | Edge | During an `ACTIVE` assignment, an off-task episode (`PHONE_IN_USE`, `HEAD_DOWN`, `OTHER`) or a posture warning (`POSTURE_WARNING`, `LEAN_WARNING`) saves the confirming frame. One per episode; ≤ 1 per kind per 5 min; ≤ 20 per assignment | Never in self time, `PAUSED` or capture mode | — |
| 4 | Student | An evidence notice shows the photo for a few seconds: "Photo saved for your guardian: phone in use" with **That's not right** (optional note) | `POST /api/evidence/{id}/dispute` | overlay on C-03 |
| 5 | Edge | Uploads like a hand-in: disk queue while offline, presigned PUT, Pi copy deleted after upload | `POST /v1/devices/{thingId}/evidence` | — |
| 6 | Guardian | In the report, episodes with a photo carry a camera icon; tapping opens the photo with its label, time and any dispute note. **Delete photo** removes it early | `GET /v1/assignments/{id}/evidence`, `DELETE /v1/evidence/{id}` | P-08 |

| Case | What happens | Screen |
|---|---|---|
| Upload failed or desk offline | Photo waits in the queue; P-08 shows "1 photo still on the desk" until it arrives | P-08 |
| Limit reached (20) | No more photos this assignment; the report says "Photo limit reached" | P-08 |
| Photo kind turned off mid-assignment | Takes effect at the next assignment; photos already taken stay | C-10 |
| Solo learner | Same rule in My rules; photos are only for the learner | P-13 |

Full frames can show the student's face and room. That is accepted for the demo; spec §8.3 lists how a real deployment would narrow it. The same holds for tier-3 check photos: since 2026-12-02 they are whole frames (owner decision, spec §5.4), RAM only and never stored.

**Screens:** P-03, P-08, C-03 (evidence notice), C-10

---

## Flow 12 — Asian Parent Mode

**Goal:** the guardian turns the desk into the full stereotype in one tap, and every guardian-facing text speaks in that voice, with real numbers.
**Starts:** Family rules (P-03), or Flow 1 step 10.
**Ends:** reports, nudges and the weekly report in Asian Parent Mode.

| # | Who | Sees / does | System | Screen |
|---|---|---|---|---|
| 1 | Guardian | Picks the **Asian Parent Mode** card. A sheet lists what changes: "Photos of off-task moments and posture warnings · random checks twice as often · buzzer on · Asian Parent nudges · cousin comparison in reports". **Apply** / Cancel | Preset (D26) | P-03 |
| 2 | Guardian | Optionally names the cousin ("Cousin Bank") | `cousin_name` | P-03 |
| 3 | Student | Console: "Your guardian switched to Asian Parent Mode. Photos of off-task moments and posture warnings start with your next assignment." C-10 lists the rules | `settings` Shadow; Console wording stays calm (D28) | C-01, C-10 |
| 4 | Guardian | During an assignment, **Nudge** shows the Asian Parent presets: "Your cousin is still studying.", "Phone. Now. In the parking spot.", "Sit up straight. Doctors don't slouch.", "Mom is watching. Lovingly." | `cmd` `nudge` | P-07 |
| 5 | Student | Chirp + message from Mom in her words | — | C-03 |
| 6 | Guardian | Report: real numbers, persona narrative ("34 minutes on task. Good. But 4 minutes on the phone? …"), evidence photos on the timeline, and the cousin line with its small-print footnote | `GET …/report` | P-08 |
| 7 | Guardian | Weekly report: the student's trend, plus "Cousin Bank did 4 h 15 min this week" | `GET …/weekly` | P-09 |
| 8 | Guardian | Changes one rule (e.g. turns posture photos off): the persona chip reads **Custom** | — | P-03 |

| Case | What happens | Screen |
|---|---|---|
| Model unavailable | The template narrative in the same persona; numbers unchanged | P-08 |
| Student improves | The cousin's figure rises with theirs (D27) | P-09 |
| Switch back to Supportive | Offers the Supportive preset; the cousin and Asian Parent nudges disappear; photos already taken stay until their 30 days | P-03 |
| Solo learner | Asian Parent Mode is available as "Strict coach"; the cousin still appears, for the learner themself | P-13 |

**Screens:** P-03, P-07, P-08, P-09, C-01, C-03, C-10

---

## 7. Checklist for the wireframes

- Every screen in §0.2 appears at least once.
- C-03 is drawn for **lower secondary** and **elementary** wording.
- C-03 shows the check indicator, lock banner and an off-task verdict; C-04 shows the paused screen.
- C-09 is drawn in four states: queued (offline), checking, failed (Retry + Mark as done instead), result + guardian decision.
- P-07 shows the Peek result, a `rate_limited` nudge reply and the "Paused by the student" banner.
- P-08 shows the full §6.5 report with an AI-checked photo and Accept / Redo.
- Empty and error states from §9.6 and Flow 6 have a home on a screen.
- No screen shows a live camera feed to the guardian. Live previews (C-06, C-18) stay local to the Console. Evidence photos (D25) are stills, shown in P-08 and on the Console.
- P-03 shows the evidence photo switches; P-08 shows a timeline photo with a dispute note; C-03 shows the evidence notice.
- P-03 shows the persona cards and the Asian Parent preset sheet; P-07 shows the Asian Parent nudge presets; P-08 and P-09 show the persona narrative and the fictional-cousin line with its footnote.
- Errors are toasts (D15); every board has a light and a dark theme.
- C-14 shows every live value (posture, chair, temperature, humidity, noise, light estimate, score) and one with "No reading"; a reminder card (D17).
- C-17 shows a healthy part, a chair that isn't reporting with its hint, and a low chair battery.
- P-11 shows a shared scope with charts and a private scope.
