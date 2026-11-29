# FocusGuard

A local-first smart study desk prototype based on [the project design](FocusGuard_Privacy_Aware_Smart_Study_Desk.md). Its dashboard brings together binary occupancy, camera posture, noise level (dBFS from the Pi's I2S microphone), temperature, humidity, and Smart Chair IMU readings (gyroscope rotation rates plus gravity-mitigated dynamic acceleration). The [Study Condition Score v2](docs/ARCHITECTURE.md#study-condition-score-v2) shows how current conditions contribute to the score and how much sensor data is available.

The application runs immediately with a sensor simulator. In hardware mode the same decision engine reads the Raspberry Pi's own parts in-process, from the backend: the DHT11 temperature/humidity sensor, the I2S microphone, the CSI camera and the buzzer, plus a continuous-rotation pan servo that keeps the user centred in frame (`backend/hardware/`, `backend/hardware_runtime.py`). There is no separate Pi gateway process and no gateway MQTT topics; MQTT only carries outbound system events and the chair library's own traffic. The chair is the separate [Smart Chair](https://github.com/Okumans/chair) project, installed into the backend as the `chair-mqtt` uv dependency from its [v1.2 release wheel](https://github.com/Okumans/chair/releases/tag/v1.2); FocusGuard must reach it only through that library (`chair_mqtt.ChairClient`), never by subscribing to chair MQTT topics. `backend/chair.py` runs that client (set `CHAIR_ENABLED=true` and the `CHAIR_*` settings; off by default); when it is off or the chair is unavailable, presence falls back to the camera alone. Simulated values are visibly labeled and kept separate from hardware readings. Python performs MediaPipe inference, calibration and all posture logic on the backend PC or Raspberry Pi. Posture is `UNKNOWN` while the camera is moving, and the dashboard's light level is a camera-based *estimate* for display only. The default input captures a camera attached to that backend. An optional **PC camera mode** captures the browser computer's webcam for demos and sends bounded JPEG frames to the same Python pipeline. Frames are not recorded or sent to cloud AI; backend debug preview is off by default.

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

1. The overview starts a simulated session automatically when occupancy is detected.
2. Select **Try a scenario**, then **Enable fast rules** for a presentation. Try **A noisy room**, **Feeling the heat**, **Leaning to one side**, and **Chair movement**. Watch the score contributors and the Chair motion (IMU) card change.
3. Try **Step away**, **Camera disconnected**, **An uncertain pose**, and **Sensor network offline**. Sensor freshness and confidence determine which inputs remain usable.
4. Pause, resume, or take a movement break. End the session to save its time-weighted statistics, structured summary, and 4-part SCI breakdown, then generate its reflection in **Session history**.
5. Inspect score coverage, occupancy and posture timelines, environmental trends, gyroscope rotation rate, gravity-mitigated dynamic acceleration, and the warning heatmap in **Analytics**. Download timestamped CSV data with **Export data**.
6. Tune thresholds, weights, and reminders in **Rules & settings**. Cloud summaries are opt-in. Fast demo timing persists until you change it.

The desk illustration displays a categorical posture state. For real camera processing, run these commands from `backend/` to install the vision extra, verify the model, and start with camera support:

```sh
uv run --locked --extra vision python -m backend.vision.model --download
uv run --locked --extra vision uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Then open **Overview → Python camera · pose lab → Start backend camera**, select the backend camera index and Front/Side, sit upright, and choose **Calibrate upright posture**. Front view supports a reliable head and both shoulders above a desk; hips are optional. Python logs posture/reason/FPS in the terminal. **Enable local debug preview** optionally streams a skeleton image without recording.

For testing in Demo workspace, enable **PC camera mode** and allow browser camera permission. The browser sends frames to Python for processing and shows a local webcam preview. Calibrate this input separately. **Turn PC camera mode off** to restore the previous Python backend camera index, view, preview and numeric calibration; it resumes if previously running, or stays idle if it was idle. Permission failure or connection loss also releases PC capture and restores the prior backend selection. The remaining demo sensors stay simulated. **Use simulated vision** explicitly selects generated posture. See the [camera guide](docs/PC_CAMERA.md) for setup, debugging and Pi deployment.
The latest edge-case rules compare the head/shoulder level and reliable upper-body Z geometry against your personal baseline, including lowered/reclined SLOUCH with an upright-looking face. Recalibrate after updating. The supplied 16 images (including nested edge-case folders) now match their filename labels in both raw and browser-JPEG tuning replay; this is not independent accuracy. See [the reproducible tuning report](evaluation/pc_dataset.md).

## Technology choices

| Layer | Implementation | Purpose |
|---|---|---|
| Dashboard | React 19, strict TypeScript 6, Tailwind CSS 4 | Typed component-based interface and responsive styling |
| Frontend tooling | Node.js 24 LTS, npm lockfile, Vite 8, ESLint | Reproducible builds, hot reload, static analysis |
| Frontend data and forms | TanStack Query 5, React Router 7, React Hook Form + Zod | Server-state caching, live updates, navigation and validated settings |
| Charts and UI | Recharts 3, Lucide React | Time-series charts and consistent icons |
| Camera processing | Python MediaPipe Tasks, OpenCV / Picamera2, shared calibrated classifier | Capture, inference, posture labels and terminal diagnostics on backend PC or Pi |
| Local service | Python with uv, FastAPI, Pydantic, Uvicorn, pyright (strict) | Locked backend environment, validated HTTP API, WebSocket feed, deterministic decision engine, strictly typed backend |
| Local journal | SQLite with timestamped records | Zero-service demo, settings/sessions/history persistence |
| IoT transport | Mosquitto MQTT 3.1.1, Paho | Outbound `focusguard/system/event` events (hardware mode only); the chair uses its own MQTT 5 library traffic |
| Smart Chair | [Smart Chair](https://github.com/Okumans/chair) v1.2, `chair-mqtt` release wheel: ESP32-C3 + ESP32-S3, ESP-NOW, Pi bridge, `chair_mqtt` library (MQTT 5) | Digital seat-contact occupancy and raw MPU6050 movement scaled to °/s and gravity-mitigated dynamic `g` (`accel_x/y/z`, `accel_dyn_g`) + motion episodes; consumed only through `ChairClient` (`backend/chair.py`) |
| Pi hardware (in the backend) | Picamera2, MediaPipe Tasks, Blinka/adafruit_dht, sounddevice, gpiozero + lgpio | Local pose inference, DHT11 temperature/humidity, I2S microphone level (dBFS), buzzer, camera pan servo |
| Time-series stack | InfluxDB v2 + provisioned Grafana dashboard | Local time-series storage and course-required historical monitoring |
| Optional AI | AWS Bedrock Converse via boto3 | Aggregate-only session interpretation, with local fallback |
| Evaluation | Standard-library Python CLI + unittest | Classification metrics, FPS, latency analysis |

Node.js provides the standard frontend development and build runtime. FastAPI keeps the rules, sensor integration, and hardware-facing API in Python alongside the Raspberry Pi code, and replaces the document's optional Node-RED layer. The dedicated React dashboard supplements Grafana. SQLite makes the standalone demo practical; the Docker stack enables InfluxDB and Grafana for the integrated IoT prototype. The production API exposes only `frontend/dist/`; a missing build returns setup instructions with HTTP 503. Docker builds the frontend in a Node stage and copies only compiled assets into the Python runtime image.

## Hardware and full local stack

For camera and GPIO deployment, use **64-bit Raspberry Pi OS Trixie and its system Python 3.13**. The backend is the single Pi edge program: it owns the camera, reads the DHT11 and microphone, drives the buzzer and pan servo, and publishes nothing but system events over MQTT. The former `raspberry_pi/` gateway is gone. Select the hardware layer with `HARDWARE_PROFILE=pi|laptop|none` (auto-detected when unset) and install with `uv sync ... --extra vision --extra hardware`. The hardware guide covers the apt packages, the PWM overlay, GPIO permissions and MQTT configuration. [Raspberry Pi setup](docs/HARDWARE.md). Bench numbers belong in [`../pi_hub/docs/BENCH_RESULTS.md`](../pi_hub/docs/BENCH_RESULTS.md); none are claimed here.

To start Mosquitto, InfluxDB, Grafana, and the app with Docker:

```sh
python infrastructure/setup.py
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up --build -d
```

Generated credentials stay in ignored files. The app is at port **8000**, Grafana at **3001**, and InfluxDB at **8086**. Stop the standalone app first to free port 8000. All services bind to loopback by default. Follow the hardware guide's authenticated LAN instructions to connect physical nodes.

Switch **Devices & network → Data source → Real hardware**, or set `FOCUSGUARD_MODE=hardware` in `backend/.env` before starting the API. Hardware mode starts the DHT11 and microphone readers and lets warnings sound the buzzer (two short beeps). `MQTT_ENABLED=true` and a broker address are only needed to publish system events or to reach the chair.

## Privacy and failure behavior

- Python processes camera frames and body landmarks locally. Dashboard status contains derived labels and diagnostics. The optional local MJPEG debug preview sends images while explicitly enabled. Camera recordings and landmark arrays stay out of SQLite, Influx, CSV and cloud summaries. The microphone is reduced to a numeric dBFS level on the Pi; audio is never recorded. See [PC_CAMERA.md](docs/PC_CAMERA.md) for model provenance and SDK privacy scope.
- Low-confidence or stale vision is excluded from posture warnings. Independent environment sensors continue when the camera fails.
- Rules use sustained conditions and cooldowns. No actuator depends on a cloud AI response.
- Cloud AI is disabled by default. Configure `BEDROCK_MODEL_ID` and AWS credentials on the server, then enable consent in settings. Session summaries send an allowlisted aggregate object. Failed or unconfigured AI falls back to an explicitly labeled local summary.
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

Tests exercise rule timing, silent hints (`LEAN_WARNING`, `WARM_WARNING`, `HUMIDITY_WARNING`), cooldowns, occupancy, staleness, sensor fusion, camera-fallback scoring, break/session accounting, time-weighted session summaries and 4-part SCI (`backend/session_summary.py`), gravity-mitigated accelerometer RMS and motion episodes, persistence, backend camera lifecycle, Python posture classification, controls, input validation, privacy boundaries, AI failure, and the Pi hardware layer (against fakes). Pyright strict mode must report 0 errors for the backend. They use isolated stores and controlled time.

See the **[verification record](docs/VERIFICATION.md)** for the software checks and their limits. React behavior tests use Vitest, React Testing Library, and jsdom; Python tests cover backend and hardware-adapter behavior. Browser layout, real services, and physical hardware require separate validation.

Use **[evaluation/README.md](evaluation/README.md)** to collect and report real data. Its CLI computes posture precision/recall/F1/confusion matrix, observed FPS and latency statistics. The included CSV is marked synthetic and requires an explicit flag; it does not represent measured performance.

The software demo and integrations are implemented. Physical sensor accuracy, Raspberry Pi inference speed, pan-tracking behavior, buzzer and servo behavior, and end-to-end hardware latency must be verified on the assembled desk. No physical measurements are claimed here.

## Project map

```text
frontend/           React / TypeScript / Tailwind dashboard, Node build, component tests
backend/            API, shared Python vision, in-process Pi hardware, rules, journal, MQTT/Influx/Bedrock
infrastructure/     Compose stack, credentials setup, MQTT, Grafana provisioning
evaluation/         Metrics CLI, synthetic example, protocol
tests/              Deterministic behavior and integration checks
docs/               Hardware guide, requirements mapping, demo walkthrough
```

Start with the **[architecture and design](docs/ARCHITECTURE.md)**, **[demo walkthrough](docs/DEMO.md)**, **[requirements traceability](docs/REQUIREMENTS.md)**, and **[API reference](backend/API.md)**. Optional stretch ideas such as multi-desk identity, mobile notifications, OTA updates, cloud synchronization, and a trained advanced classifier are documented as future work. Presentation assets and a recording require the assembled hardware and real experimental evidence.
