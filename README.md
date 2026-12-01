# FocusGuard

## ParentSense, in one paragraph

ParentSense is a smart study desk for a university IoT final project. It plays on the stereotype of the Asian parent who wants their child to succeed so badly that they control everything, and it is built for exactly that parent: assign homework from your phone, see whether the time was spent on task, read a report in **Asian Parent Mode**, and compare your child with a cousin who doesn't exist. The joke works because the data is real.

This repository holds all of ParentSense except the chair: FocusGuard (the program on the Raspberry Pi) with the ParentSense edge modules, the Student Console, the AWS cloud (`cloud/`), the Guardian Portal (`portal/`) and the shared payload package (`contracts/`). The MVP loop is built: a guardian assigns work in the Portal, the desk runs and checks it, the student hands it in, and the guardian reads a persona report. A few designed pieces are not built yet; the [architecture guide](docs/ARCHITECTURE.md#2-built-and-not-built) lists them. For how it is built, read the architecture guide (every part and how they interact), then the [user flows](docs/ParentSense_User_Flows.md) and the [v3 spec](docs/Asian_Parent_V3_IDEA.md).

## Why each feature exists

Every feature answers a gap in one parent question: **"Was it good study time?"** That means three things: the time was spent on task, in conditions that let the student work, and without the student's body paying for it; and, when there was work, the work was done. The tables below pair each gap with the feature that closes it and the reason it is built that way. Spec references: [`Asian_Parent_V3_IDEA.md`](docs/Asian_Parent_V3_IDEA.md) §1 (principles), §5 (checks), §6 (hand-in, evidence photos), §7 (reports), §7.3 (personas, cousin); the decisions list in [`ParentSense_User_Flows.md`](docs/ParentSense_User_Flows.md).

### The core gap: "I was studying" can't be checked

| Gap | Feature | Why this way |
|---|---|---|
| The parent can't watch all evening | **Assignments with a time window**, set from the phone | The parent defines what "studying" means up front. The desk opens and closes the window itself, even offline |
| Sitting at the desk isn't studying | **Evidence ledger**: every minute is on task, screen, off task, break, unverified or offline | A missing reading counts as **unverified**, never "studied", so gaps can't inflate the result |
| The student is there but on the phone | **Activity checks**: posture, then an on-device detector, then cloud AI only when unsure | Tiers keep most decisions on the Pi. **Random spot checks** make them unpredictable. A **phone parking spot** gives the phone a visible place to be away |
| Being at the desk doesn't prove the work got done | **Hand-in**: photo at the desk, file upload, or mark as done; AI checks subject and completeness; the guardian taps **Accept** or **Redo** | A faked pose doesn't fake a filled-in page. **Study blocks** ("read for 30 min") skip the hand-in because there's nothing to hand in |
| The student switches the desk to demo mode or changes settings mid-assignment | **Window lock** | Demo mode and setting changes are blocked during an assignment, and every attempt is recorded |

### Is it good study time? Posture and the room

Being on task is half the answer. The other half is whether the desk let the student work well, and whether three hours at it cost them their back or their eyes. These are the oldest parts of the project (FocusGuard) and they run on real hardware today.

| Gap | Feature | Why this way |
|---|---|---|
| Hours of slouching hurt the student, and the parent worries about it as much as grades | **Posture**: the camera classifies six labels; a sustained slouch fires a warning and two beeps, a lean gives a silent hint | Health is a parent goal ("Sit up straight. Doctors don't slouch."). Low-confidence or stale posture never warns, so the buzzer is earned |
| Long sitting and screen time go unnoticed | **Break and eye-break reminders**, timed by the Smart Chair's sitting time and the session's screen time | The chair knows when the student actually sat down and whether they have moved, so a break is suggested when it is due, not on a fixed clock |
| A report that only says "12 min off task" blames the student for a bad room | **Room readings** (temperature, humidity, noise level) with limits, and a **Conditions** block in every assignment report | The report can say off-task time rose after 19:40, while the room was 31 °C and louder than the limit. The parent can fix the room instead of scolding the kid |
| The student has no way to say "it was too hot, too loud" | The same readings, visible to the student on My desk and in the shared report | Conditions back the student's side of the story, which fits the dispute and transparency ideas |
| Nobody agrees what a good desk is | **Study conditions score** (posture 35 %, noise 30 %, temperature 20 %, humidity 15 %) and **comfort proposals**: the guardian suggests limits, the student accepts them on the desk | One number to track, with its four parts shown. Limits are agreed rather than imposed |

Guardrails: the score describes the desk, never how focused the student is. Reports say conditions **coincided** with off-task time, never that they caused it, because no such link has been measured. Noise is a relative level (uncalibrated dBFS), not decibels. A missing reading is "No reading", never 0. In Asian Parent Mode the tone changes ("Posture warnings: 4. Your back will thank you later. Cousin Bank sits straight."), the numbers don't.

### What the stereotypical parent wants on top

| Want | Feature | Why this way |
|---|---|---|
| "Show me proof" | **Evidence photos** of phone use or slouching, turned on per kind by the guardian | Numbers alone feel abstract to this parent. The student sees each photo and can tap **"That's not right"**, so a wrong detection (a calculator taken for a phone) can be disputed |
| "Fix it right now" | **Nudge** (message and chirp), **Peek** (check now), the **buzzer** for confirmed phone use | The parent acts in the moment without a live camera feed. Every command expires and is acknowledged |
| "Why can't you be like your cousin?" | **Fictional cousin** in reports | The "son of mom's friend" trope. One invented cousin, not a leaderboard, so no real child is ever compared. Their figure is the student's real number × 1.10–1.35, so the cousin improves when the student does, and a footnote says it's fictional |
| The parent doesn't want ten switches | **Asian Parent Mode** persona preset | One tap turns on photos, denser checks, the buzzer, strict nudges and the cousin. **Supportive** is the gentle alternative |
| Is one bad evening a pattern? | **Weekly report** | Trends over the week instead of judging a single session |

### Gaps that would sink the product at home

| Gap | Feature | Why this way |
|---|---|---|
| A student fights a pure spy device | **Self time belongs to the student**: no monitoring outside assignments, plus a posture coach, break reminders and their own history | It gives the student a reason to like the desk. This is the original FocusGuard project |
| Hidden monitoring breeds distrust | **Transparency**: "What my guardian sees" on the Console, and calm Console wording even in Asian Parent Mode | The joke is aimed at the parent, not the student |
| The camera alone gets presence wrong (out of frame, turned away) | **Smart Chair** seat contact and IMU | Presence comes from the chair first, with the camera as fallback. The chair also gives sitting time and movement for break reminders |
| Home Wi-Fi drops | **The edge decides everything**, with a durable outbox | Nothing breaks at the desk. Offline minutes show up honestly in the ledger |
| No parent on the account | **Solo mode** | The same desk as a self-discipline tool, with reports private to the learner |

## FocusGuard

A local-first smart study desk prototype based on [the project design](FocusGuard_Privacy_Aware_Smart_Study_Desk.md). Its dashboard brings together binary occupancy, camera posture, noise level (dBFS from the Pi's I2S microphone), temperature, humidity, and Smart Chair IMU readings (gyroscope rotation rates plus gravity-mitigated dynamic acceleration). The [Study Condition Score v2](docs/ARCHITECTURE.md#92-study-condition-score-v2) shows how current conditions contribute to the score and how much sensor data is available.

The application runs immediately with a sensor simulator. In hardware mode the same decision engine reads the Raspberry Pi's own parts in-process, from the backend: the DHT11 temperature/humidity sensor, the I2S microphone, the CSI camera and the buzzer, plus a continuous-rotation pan servo that keeps the user centred in frame (`backend/hardware/`, `backend/hardware_runtime.py`). There is no separate Pi gateway process and no gateway MQTT topics; MQTT only carries outbound system events and the chair library's own traffic. The chair is the separate [Smart Chair](https://github.com/Okumans/chair) project, installed into the backend as the `chair-mqtt` uv dependency from its [v1.2 release wheel](https://github.com/Okumans/chair/releases/tag/v1.2); FocusGuard must reach it only through that library (`chair_mqtt.ChairClient`), never by subscribing to chair MQTT topics. `backend/chair.py` runs that client (set `CHAIR_ENABLED=true` and the `CHAIR_*` settings; off by default); when it is off or the chair is unavailable, presence falls back to the camera alone. Simulated values are visibly labeled and kept separate from hardware readings. Python performs MediaPipe inference, calibration and all posture logic on the backend PC or Raspberry Pi. Posture is `UNKNOWN` while the camera is moving, and the dashboard's light level is a camera-based *estimate* for display only. The default input captures a camera attached to that backend. An optional **PC camera mode** captures the browser computer's webcam for demos and sends bounded JPEG frames to the same Python pipeline. Frames are not recorded. During an assignment, and only when the family allows it, a below-the-shoulders desk crop goes to the cloud vision check in memory and is never stored; hand-in pages and opted-in evidence photos are uploaded with a 30-day lifetime. Backend debug preview is off by default.

## Run it

The backend's uv environment installs `chair-mqtt` from the Smart Chair release wheel, pinned with its hash in `backend/uv.lock`; to upgrade, change the wheel URL in `backend/pyproject.toml` and run `uv lock`. Install **uv**, **Python 3.11 or newer**, and **Node.js 24 LTS (24.15 or newer)**. Use the Raspberry Pi instructions below for physical camera and GPIO setup. [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

Build the dashboard from `frontend/`:

```sh
npm ci
npm run build
```

To build from the repository root, run `npm --prefix frontend ci` to install the frontend dependencies, then run `npm run build`.

Start the API from `backend/`:

```sh
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)**. uv creates `backend/.venv` from `backend/uv.lock`. Settings come from `backend/.env` when present, and SQLite stores readings and sessions in `backend/data/`. To customize the backend on a laptop, copy `backend/.env.demo.example` (simulator) to `backend/.env`; `backend/.env.example` holds the Pi desk settings (hardware mode, local Mosquitto, Smart Chair). FastAPI serves the compiled dashboard, and Node.js is only needed to build it or run Vite.

If you're moving settings from the old root template, update paths relative to `backend/`. For example, change `FOCUSGUARD_DB=backend/data/focusguard.sqlite3` to `FOCUSGUARD_DB=data/focusguard.sqlite3`.

For development, run `npm run dev` from `frontend/` in a separate terminal and open **[http://127.0.0.1:5173](http://127.0.0.1:5173)**. Vite uses the API on port 8000 by default. To change the target, copy `frontend/.env.example` to `frontend/.env` and set `FOCUSGUARD_API_ORIGIN`. [Frontend commands and settings](frontend/README.md)

You can also run both tools from another directory by passing the checkout paths:

```sh
npm --prefix /path/to/focusguard/frontend ci
npm --prefix /path/to/focusguard/frontend run build
uv run --project /path/to/focusguard/backend --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

On Windows, use `npm.cmd` if PowerShell blocks the `npm` shim. `start.ps1` is an optional convenience wrapper for the same npm and uv commands.

## Try the complete flow

The full walkthrough, including the ParentSense loop with the Portal, is in [DEMO.md](docs/DEMO.md). On a laptop, without hardware:

1. A simulated session starts by itself when occupancy is detected. **My desk** shows the session, posture, the Smart Chair card, the room and the study conditions score.
2. In a development build (`npm run dev`), open **Admin → Developer → Open the scenario lab** and **Enable fast rules** for a presentation. Try **A noisy room**, **Feeling the heat**, **Leaning to one side**, **Chair movement**, **Step away**, **Camera disconnected**, **An uncertain pose** and **Sensor network offline**. Sensor freshness and confidence decide which inputs stay usable.
3. Pause, resume or take a break. End the session to save its time-weighted statistics and 4-part score breakdown; open it from the journal on **History** for its summary and reflection.
4. **History** charts the condition score, posture, temperature, humidity, noise, warnings and events, and sensor details for Last hour / Today / 7 days, and exports CSV.
5. **Settings** holds reminder thresholds and sound; **Admin** (PIN) holds sensor timing, score weights and camera setup. Cloud summaries are opt-in.

The desk illustration displays a categorical posture state. For real camera processing, run these commands from `backend/` to install the vision extra, verify the model, and start with camera support:

```sh
uv run --locked --extra vision python -m backend.vision.model --download
uv run --locked --extra vision uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Then open **Admin → Camera setup → Start camera**. The desk model classifies before calibration; for a sharper result sit upright and calibrate when the Console suggests it. Front view supports a reliable head and both shoulders above a desk; hips are optional. Python logs posture/reason/FPS in the terminal. **Enable local debug preview** optionally streams a skeleton image without recording.

For testing in a development build, open **Admin → Developer**, select the **PC camera** vision source and allow browser camera permission. The browser sends frames to Python for processing and shows a local webcam preview. Calibrate this input separately. **Turn PC camera mode off** to restore the previous Python backend camera index, view, preview and numeric calibration; it resumes if previously running, or stays idle if it was idle. Permission failure or connection loss also releases PC capture and restores the prior backend selection. The remaining demo sensors stay simulated. **Use simulated vision** explicitly selects generated posture. See the [camera guide](docs/PC_CAMERA.md) for setup, debugging and Pi deployment.
The latest edge-case rules compare the head/shoulder level and reliable upper-body Z geometry against your personal baseline, including lowered/reclined SLOUCH with an upright-looking face. Recalibrate after updating. The supplied 16 images (including nested edge-case folders) now match their filename labels in both raw and browser-JPEG tuning replay; this is not independent accuracy. See [the reproducible tuning report](evaluation/pc_dataset.md).

## Technology choices

| Layer | Implementation | Purpose |
|---|---|---|
| Dashboard | React 19, strict TypeScript 6, Tailwind CSS 4 | Typed component-based interface and responsive styling |
| Frontend tooling | Node.js 24 LTS, npm lockfile, Vite 8, ESLint | Reproducible builds, hot reload, static analysis |
| Frontend data and forms | TanStack Query 5, React Router 7, React Hook Form + Zod | Server-state caching, live updates, navigation and validated settings |
| Charts and UI | Recharts 3, Lucide React | Time-series charts and consistent icons |
| Camera processing | [Mode 6 desk vision](docs/PC_CAMERA.md#mode-6-adapted-posture-and-phone-detection), OpenCV / Picamera2 | Capture, inference, posture labels and terminal diagnostics on backend PC or Pi |
| Local service | Python with uv, FastAPI, Pydantic, Uvicorn, pyright (strict) | Locked backend environment, validated HTTP API, WebSocket feed, deterministic decision engine, strictly typed backend |
| Local journal | SQLite with timestamped records | Zero-service demo, settings/sessions/history persistence |
| IoT transport | Mosquitto MQTT 3.1.1, Paho | Outbound `focusguard/system/event` events (hardware mode only); the chair uses its own MQTT 5 library traffic |
| Smart Chair | [Smart Chair](https://github.com/Okumans/chair) v1.2, `chair-mqtt` release wheel: ESP32-C3 + ESP32-S3, ESP-NOW, Pi bridge, `chair_mqtt` library (MQTT 5) | Digital seat-contact occupancy and raw MPU6050 movement scaled to °/s and gravity-mitigated dynamic `g` (`accel_x/y/z`, `accel_dyn_g`) + motion episodes; consumed only through `ChairClient` (`backend/chair.py`) |
| Pi hardware (in the backend) | Picamera2, MediaPipe Tasks, Blinka/adafruit_dht, sounddevice, gpiozero + lgpio | Local pose inference, DHT11 temperature/humidity, I2S microphone level (dBFS), buzzer, camera pan servo |
| Time-series stack | InfluxDB v2 | Receives a copy of every reading and event in the Docker stack (the app itself runs without it). The Console's My history page reads SQLite, not InfluxDB |
| Optional AI | Google Cloud Gemini | Aggregate-only session interpretation, with local fallback |
| ParentSense edge | `backend/parentsense/`, paho-mqtt, SQLite outbox | Assignments, evidence ledger, window lock, activity checks, hand-in, evidence photos, AWS IoT bridge |
| Cloud | AWS IoT Core, Lambda (Python, FastAPI), API Gateway, Cognito, DynamoDB, S3, CloudFront, InfluxDB on EC2, Terraform; Gemini through workload identity federation | Pairing, rule and assignment delivery, ingest, vision and hand-in checks, persona reports |
| Guardian Portal | React 19, TypeScript, Vite, TanStack Query, generated OpenAPI client | Phone-first guardian app on S3 + CloudFront |
| Shared payloads | `contracts/` (pydantic) | Enums, models, state transitions and MQTT/Shadow/`cmd` shapes used by the edge and the cloud |
| Evaluation | Standard-library Python CLI + unittest | Classification metrics, FPS, latency analysis |

Node.js provides the standard frontend development and build runtime. FastAPI keeps the rules, sensor integration, and hardware-facing API in Python alongside the Raspberry Pi code, and replaces the document's optional Node-RED layer. Historical monitoring (condition score, posture, temperature, humidity, noise, warnings and events, and sensor details) lives in the Console's **My history** page, read from SQLite through `/api/history/buckets` and `/api/events`. SQLite makes the standalone demo practical; the Docker stack also runs InfluxDB, which receives a copy of the readings and events for the integrated IoT prototype; the app works without it. The production API exposes only `frontend/dist/`; a missing build returns setup instructions with HTTP 503. Docker builds the frontend in a Node stage and copies only compiled assets into the Python runtime image.

## Hardware and full local stack

For camera and GPIO deployment, use **64-bit Raspberry Pi OS Trixie and its system Python 3.13**. The backend is the single Pi edge program: it owns the camera, reads the DHT11 and microphone, drives the buzzer and pan servo, and publishes nothing but system events over MQTT. The former `raspberry_pi/` gateway is gone. Select the hardware layer with `HARDWARE_PROFILE=pi|laptop|none` (auto-detected when unset) and install with `uv sync ... --extra vision --extra hardware`. The hardware guide covers the apt packages, the PWM overlay, GPIO permissions and MQTT configuration. [Raspberry Pi setup](docs/HARDWARE.md). Bench numbers belong in [`../pi_hub/docs/BENCH_RESULTS.md`](../pi_hub/docs/BENCH_RESULTS.md); none are claimed here.

To start Mosquitto, InfluxDB, and the app with Docker:

```sh
python infrastructure/setup.py
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up --build -d
```

Generated credentials stay in ignored files. An install from before Grafana was removed keeps its old container and volume: run `docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up -d --remove-orphans` once, and `docker volume rm focusguard_grafana-data` to delete its data. The app is at port **8000** and InfluxDB at **8086**. Stop the standalone app first to free port 8000. All services bind to loopback by default. Follow the hardware guide's authenticated LAN instructions to connect physical nodes.

Switch **Devices & network → Data source → Real hardware**, or set `FOCUSGUARD_MODE=hardware` in `backend/.env` before starting the API. Hardware mode starts the DHT11 and microphone readers and lets warnings sound the buzzer (two short beeps). `MQTT_ENABLED=true` and a broker address are only needed to publish system events or to reach the chair.

## Privacy and failure behavior

- Python processes camera frames and body landmarks locally. Dashboard status contains derived labels and diagnostics. The optional local MJPEG debug preview sends images while explicitly enabled. Camera recordings and landmark arrays stay out of SQLite, Influx, CSV and cloud summaries. The only images that leave the Pi are the ParentSense check photos (the whole frame, head included, by owner decision; RAM only and never stored, so the cloud AI sees the student's face during a check, a stated privacy limitation), hand-in pages and evidence photos described in the [architecture guide](docs/ARCHITECTURE.md#6-where-data-lives). The microphone is reduced to a numeric dBFS level on the Pi; audio is never recorded. See [PC_CAMERA.md](docs/PC_CAMERA.md) for model provenance and SDK privacy scope.
- Low-confidence or stale vision is excluded from posture warnings. Independent environment sensors continue when the camera fails.
- Rules use sustained conditions and cooldowns. Comfort warnings never depend on cloud AI. The ParentSense enforcement buzzer needs two agreeing cloud verdicts and only sounds when the family turned it on.
- Cloud AI is disabled by default. Configure `GEMINI_SUMMARY_PROJECT` and Google Cloud Application Default Credentials on the server, then enable consent in settings. Session summaries send an allowlisted aggregate object. Failed or unconfigured AI falls back to an explicitly labeled local summary.
- The dashboard and API are intended for a trusted local network. Keep the default loopback binding or put authenticated access in front of a shared deployment. The MQTT authentication overlay is included.

The Study Condition Score is a configurable engineering heuristic for observed desk conditions. Hardware noise is uncalibrated dBFS (relative to the microphone's full scale, not dB SPL), and hardware chair occupancy and movement need `CHAIR_ENABLED=true` with a running Smart Chair bridge. The light value is an estimate from the camera image, for display only. Camera placement and occlusion affect posture geometry. See [hardware setup](docs/HARDWARE.md).

## Verify and evaluate

From the checkout root:

```sh
uv run --project backend --locked python -m unittest discover -s tests -v
uv run --project backend --locked pyright -p backend
uv run --project backend --locked python -m compileall -q backend evaluation infrastructure
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

The ParentSense packages have their own checks (CI runs all of them):

```sh
uv run --project contracts --locked python -m unittest discover -s contracts/tests -v
uv run --project cloud --locked python -m unittest discover -s cloud/tests -v
uv run --project cloud --locked pyright -p cloud
npm --prefix portal ci && npm --prefix portal run typecheck && npm --prefix portal run lint && npm --prefix portal test && npm --prefix portal run build
```

Tests exercise rule timing, silent hints (`LEAN_WARNING`, `WARM_WARNING`, `HUMIDITY_WARNING`), cooldowns, occupancy, staleness, sensor fusion, camera-fallback scoring, break/session accounting, time-weighted session summaries and 4-part SCI (`backend/session_summary.py`), gravity-mitigated accelerometer RMS and motion episodes, persistence, backend camera lifecycle, Python posture classification, controls, input validation, privacy boundaries, AI failure, and the Pi hardware layer (against fakes). Pyright strict mode must report 0 errors for the backend. They use isolated stores and controlled time.

See the **[verification record](docs/VERIFICATION.md)** for the software checks and their limits. React behavior tests use Vitest, React Testing Library, and jsdom; Python tests cover backend and hardware-adapter behavior. Browser layout, real services, and physical hardware require separate validation.

Use **[evaluation/README.md](evaluation/README.md)** to collect and report real data. Its CLI computes posture precision/recall/F1/confusion matrix, observed FPS and latency statistics. The included CSV is marked synthetic and requires an explicit flag; it does not represent measured performance.

The software demo and integrations are implemented. Physical sensor accuracy, Raspberry Pi inference speed, pan-tracking behavior, buzzer and servo behavior, and end-to-end hardware latency must be verified on the assembled desk. No physical measurements are claimed here.

## Project map

```text
frontend/           Student Console: React / TypeScript / Tailwind, served by the Pi
backend/            Edge program: API, desk vision, in-process Pi hardware, rules, journal, MQTT/Influx/Gemini
backend/parentsense/  Assignments, ledger, window lock, activity checks, hand-in, evidence photos, cloud bridge
contracts/          Shared payload models for the edge and the cloud
cloud/              Lambdas (src/), OpenAPI documents (openapi/), Terraform (infra/)
portal/             Guardian Portal: React / TypeScript, deployed to S3 + CloudFront
infrastructure/     Compose stack, credentials setup, MQTT
evaluation/         Metrics CLI, synthetic example, protocol
tests/              Deterministic behavior and integration checks
docs/               Architecture, spec, user flows, hardware guide, requirements mapping, demo walkthrough
.github/workflows/  CI and the cloud deploy
```

Start with the **[architecture and design](docs/ARCHITECTURE.md)**, **[demo walkthrough](docs/DEMO.md)**, **[requirements traceability](docs/REQUIREMENTS.md)**, and **[API reference](backend/API.md)**. Optional stretch ideas such as multi-desk identity, mobile notifications, OTA updates and a trained advanced classifier are documented as future work. Presentation assets and a recording require the assembled hardware and real experimental evidence.
