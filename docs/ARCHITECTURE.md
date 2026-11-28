# FocusGuard implementation design

This prototype follows the [source design](../FocusGuard_Privacy_Aware_Smart_Study_Desk.md). Simulator and hardware inputs feed the same deterministic Python decision engine. Camera logic also has one Python implementation shared by the backend camera service and standalone Raspberry Pi gateway.

```mermaid
flowchart LR
    SC[Smart Chair: ESP32-C3 seat contact + MPU6050] -->|ESP-NOW → ESP32-S3 → UART → Pi bridge → MQTT 5| CL[chair_mqtt.ChairClient: integration pending]
    CL -.->|Occupancy events, movement batches| F
    B[ESP32 B: PIR + noise dB with reference] -->|Metadata| M
    E[Pi BME280 + BH1750] -->|Metadata| M
    PC[PC webcam or Pi camera] --> V[Python camera service: OpenCV or Picamera2]
    BC[Browser PC webcam: demo input] -->|Bounded JPEG WebSocket| V
    V --> P[MediaPipe Tasks: local landmarks]
    P --> C[Shared Python posture classifier: calibration + geometry + temporal filtering]
    C -->|Labels, confidence, FPS, health| F[FastAPI: freshness + sensor fusion + timed rules]
    M --> F
    S[Demo environment simulator] --> F
    F --> Q[SQLite: settings + sessions + events + samples]
    F -->|Expiring commands| M
    M --> G[Pi GPIO: lamp + fan + bounded buzzer]
    G -->|Applied-state acknowledgement| M
    F -->|Buffered writes| I[InfluxDB v2]
    I --> R[Grafana]
    F -->|Derived JSON status| D[React + TypeScript + Tailwind: presentation and controls]
    D -->|Start, stop, calibrate, view, preview controls| F
    V -.->|Optional local MJPEG preview: off by default| D
    F -->|Opt-in aggregate session statistics| AI[AWS Bedrock]
    AI -->|Interpretation| F
```

The chair is the separate Smart Chair project, pinned as the `chair/` git submodule and installed into the backend as the `chair-mqtt` uv path dependency. Its own protocol, Pi bridge and MQTT 5 topics belong to that project; FocusGuard consumes chair data only through `chair_mqtt.ChairClient` and never subscribes to chair topics itself. The engine keeps chair data as an internal source (`CHAIR_SOURCE`) that MQTT and `/api/telemetry` reject. The `ChairClient` adapter that will feed it in hardware mode is not implemented yet; until then only the simulator and tests feed it.

The standalone `raspberry_pi.gateway` is an alternative camera owner. It imports `backend.vision.posture` and sends the same derived vision metadata over MQTT. Run either direct-backend camera capture or gateway capture for one physical camera. Environment/GPIO adapters can run independently where configured.

## Runtime responsibilities

`backend/vision/service.py` owns camera capture, MediaPipe Tasks inference, monotonic video timestamps, calibration commands, classification, performance diagnostics and an optional in-memory preview. Its worker thread owns the native camera and model resources. Python's shared `backend/vision/posture.py` contains the accepted upper/full-body rules; there is no duplicated frontend classifier. A calibrated reference, confidence checks and temporal stabilization convert MediaPipe landmarks into the six FocusGuard labels.

The React frontend contains API types, controls and display formatting. It polls `/api/vision/status` every 500 ms while the camera panel is mounted, and sends explicit REST commands for input/start/stop/calibration/view/preview. Optional PC camera mode captures browser webcam JPEGs and streams one frame at a time to the same Python service. It performs no inference or posture calculation. It receives derived diagnostics without body landmark arrays. Backend preview is a separate, explicitly enabled MJPEG response with the skeleton drawn in Python; browser preview is local video.

The decision engine uses an injected clock to make sustained-duration rules, session accounting and staleness deterministic in tests. The camera adapter feeds observations into that engine in process. In demo mode it selects `pc_camera`; in hardware mode it feeds the `gateway` vision source alongside actual sensor metadata. Source or mode changes clear old evidence and separate session statistics.

Node.js 24 LTS and Vite 8 build React 19, strict TypeScript 6 and Tailwind CSS 4. TanStack Query manages server state; React Router handles navigation; Recharts shows trends; React Hook Form and Zod validate settings. FastAPI serves only `frontend/dist/` in production. Vite proxies API requests in development. Neither frontend builds nor runtime require MediaPipe browser SDK/WASM assets.

SQLite provides durable local history without extra services. The full stack mirrors derived conditions and events into InfluxDB/Grafana. Influx writes and cloud summaries run outside the control loop; outages do not replace known measurements with fabricated values. SQLite remains durable while the bounded in-memory Influx retry queue reports pending/dropped counts.

## Study Condition Score v2

The score describes the conditions at an occupied desk on a 0–100 scale. Posture and noise have the largest default weights because they provide direct feedback when someone adjusts their seat or reduces a disturbance. Temperature and humidity have separate weights so each can explain the result and remain usable when the other is missing. These bands and weights are engineering defaults for the prototype.

| Input | Weight | Component out of 100 |
|---|---:|---|
| Camera posture | 35% | `GOOD` earns 100. `SLOUCH`, `LEAN_FORWARD`, and `LEAN_LEFT_RIGHT` each earn 35. They have equal deductions because the label alone does not give severity. `NO_PERSON`, `UNKNOWN`, and ambiguous or low-confidence results provide no posture evidence. |
| Noise (dB) | 30% | At or below 45 dB earns 100. It drops linearly to 0 at 75 dB. A dB reading is required for this component. |
| Temperature (°C) | 20% | 23–27 °C earns 100. It drops linearly outside that range to 0 at 13 °C and at 37 °C. |
| Humidity (% RH) | 15% | 40–60% RH earns 100. It drops linearly outside that range to 0 at 10% and at 90% RH. |

- **Occupancy decides when to score.** A current `occupied=1` allows scoring. `0` shows an empty desk. Missing or stale input shows unavailable. Occupancy has its own timeline so time away stays visible without dragging down the score.
- **Coverage decides how much evidence is available.** Coverage is the percentage of configured weight with current usable observations. With at least 50% coverage, divide the sum of weighted component scores by the sum of the available weights. A dB reading of 60 with all other components ideal gives `0.30 × 50 + 0.70 × 100 = 85`. If the camera is unavailable and the other three components are ideal, the result is 100 with 65% coverage. Below 50%, the score is unavailable. Display coverage alongside the result so missing data stays visible.
- **Gyroscope adds movement context.** Show x, y and z angular rates and the magnitude `√(x² + y² + z²)` in °/s, from the chair source only. The Smart Chair samples its MPU6050 only while occupied and reports raw accelerometer and gyroscope batches only while the chair is moving, so the adapter must convert them (131 counts per °/s); no movement exists while the seat is vacant. It shows when the chair moved and in which axis. Its mounting and orientation determine the reading, and ordinary movement can be useful while studying. It carries no score weight or alert.
- **Dashboard gives live context and historical evidence.** Overview shows presence, the score, the factors behind it and the live gyroscope. Analytics plots score, environmental readings, occupancy, camera labels and movement across the selected range. Time series preserve gaps, and the score version identifies the applicable formula. Legacy lighting and distance still serve their existing controls and warnings; distance is simulator-only because its only hardware was the removed Node A ToF sensor.

## Boundaries and state

- **Modes:** observations, sessions and events carry their mode. Demo never publishes physical actuator commands. Mode switching ends the current session, stops its camera owner and clears readings.
- **Demo camera:** real Python camera posture replaces generated vision; environment, distance and outputs remain simulated. Simulated chair occupancy and PIR motion follow reliable camera presence. Stopped, uncalibrated, uncertain or stale camera data does not manufacture a healthy posture or an occupied desk. Simulation resumes only through explicit selection.
- **Capture ownership:** native capture directly started by the dashboard stops when that page is hidden or left. Merely observing a pre-existing headless camera does not give the browser ownership. PC camera mode temporarily releases native capture and owns an exclusive token-bound browser lease; off/disconnect restores the prior native running/idle profile and its separate numeric calibration. That restored pipeline becomes backend-managed and keeps running after navigation. Explicit global stop, simulation or workspace changes cancel the lease without restart. Hardware-only `VISION_AUTOSTART` supports continuous Pi operation without a dashboard.
- **Occupancy:** fresh chair occupancy controls current presence. Without it, a confident camera person plus PIR motion must agree. The Smart Chair is event-driven and deep-sleeps while vacant (silent up to its heartbeat interval, 900 s by default), so the future adapter must hold its last occupancy fact instead of applying `sensor_stale_seconds`. Temporary absence pauses after its grace interval, and prolonged absence ends the session.
- **Session timing:** active time, continuous sitting, screen time and break time have separate counters. A completed movement break resets continuous sitting; an early return does not earn a completed break.
- **Warnings:** sustained observed conditions and per-rule cooldowns govern reminders. Vision reliability gates posture alerts. Camera failure does not disable independent environmental sensing.
- **Actuation:** automatic lamp/fan actions require presence and fresh inputs. Manual overrides remain explicit. GPIO verifies command expiry and its watchdog turns outputs off when commands stop arriving.
- **Privacy:** JSON telemetry APIs reject image/audio/landmark payloads. The dedicated PC-camera WebSocket accepts same-origin, leased binary JPEG input only, capped at 512 KiB and 1280×960 before native decode. Browser capture is at most 640×480/10 FPS with one frame in flight. Python retains frames/points only in memory. Normal status JSON contains labels and derived geometry, with `landmarks: []`. Optional local MJPEG preview transmits images to the dashboard while enabled; no images are persisted, logged or sent to Bedrock.
- **Debugging:** terminal INFO logs report camera lifecycle, actual delegate, calibration, posture transitions/reasons and rate-limited FPS/inference timings. DEBUG adds numerical derived geometry without media.
- **AI:** consent and configured credentials are required for cloud summaries. Only aggregate session statistics enter the prompt. Local fallback is labeled; model output never controls an actuator.

## Raspberry Pi 5 and verification

The Python classifier and camera service can move from a PC to the supported 64-bit Pi environment without moving logic back into React. OpenCV handles USB cameras; Picamera2 handles a configured CSI/libcamera stack. CPU is the default inference delegate. A Pi 5 GPU does not guarantee compatibility with the installed MediaPipe GPU delegate; attempted GPU initialization falls back to CPU and reports what actually runs. Measure throughput on the assembled target hardware.

The extracted screenshot fixture and `python -m evaluation.evaluate_pc_posture` preserve reproducible classifier regression checks. Frozen-landmark replay, native MediaPipe re-extraction, live webcam behavior and physical sensor performance are separate forms of evidence. Passing one does not establish the others.

See [API reference](../backend/API.md), [Python camera setup](PC_CAMERA.md), [hardware deployment](HARDWARE.md), [verification record](VERIFICATION.md) and [evaluation protocol](../evaluation/README.md). Multi-desk identity, notifications, OTA updates, cloud synchronization and a trained advanced classifier remain extensions. The prototype has one configurable study workspace.
