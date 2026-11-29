# FocusGuard implementation design

This prototype follows the [source design](../FocusGuard_Privacy_Aware_Smart_Study_Desk.md). Simulator and hardware inputs feed the same deterministic Python decision engine. Camera logic has one Python implementation in the backend. On the Raspberry Pi the same backend process also reads the DHT11 and microphone, drives the buzzer and pan servo, and runs the pan tracker (`backend/hardware/`, `backend/hardware_runtime.py`); there is no separate gateway.

```mermaid
flowchart LR
    SC[Smart Chair: ESP32-C3 seat contact + MPU6050] -->|ESP-NOW → ESP32-S3 → UART → Pi bridge → MQTT 5| CL[chair_mqtt.ChairClient in backend/chair.py]
    CL -.->|Occupancy events, movement batches| F
    E[Pi DHT11 temp/humidity + I2S mic dBFS: in-process workers] -->|pi_environment, pi_audio| F
    PC[PC webcam or Pi camera] --> V[Python camera service: OpenCV or Picamera2]
    BC[Browser PC webcam: demo input] -->|Bounded JPEG WebSocket| V
    V --> P[MediaPipe Tasks: local landmarks]
    P --> C[Shared Python posture classifier: calibration + geometry + temporal filtering]
    C -->|Labels, confidence, FPS, health| F[FastAPI: freshness + sensor fusion + timed rules]
    S[Demo environment simulator] --> F
    F --> Q[SQLite: settings + sessions + events + samples]
    F -->|Warning events flagged beep| B[In-process buzzer sink: 2 short beeps]
    V -->|Tracker state, camera moving| T[Pan tracker: continuous-rotation servo BCM13]
    F -->|system events, hardware mode| M[Mosquitto: focusguard/system/event]
    F -->|Buffered writes| I[InfluxDB v2]
    I --> R[Grafana]
    F -->|Derived JSON status| D[React + TypeScript + Tailwind: presentation and controls]
    D -->|Start, stop, calibrate, view, preview controls| F
    V -.->|Optional local MJPEG preview: off by default| D
    F -->|Opt-in aggregate session statistics| AI[AWS Bedrock]
    AI -->|Interpretation| F
```

The chair is the separate Smart Chair project, installed into the backend as the `chair-mqtt` uv dependency from its pinned v1.2 release wheel. Its own protocol, Pi bridge and MQTT 5 topics belong to that project; FocusGuard consumes chair data only through `chair_mqtt.ChairClient` and never subscribes to chair topics itself. The engine keeps chair data as an internal source (`CHAIR_SOURCE`) that no external input can write; MQTT and the removed `/api/telemetry` carry no sensor data. In hardware mode `backend/chair.py` feeds it from the library's typed callbacks: occupancy from every chair fact, ordered by `(boot_id, seq)` within a boot and by boot generation or Pi receipt time across boots, valid for `2 × heartbeat + 60 s` instead of `sensor_stale_seconds` and cleared when the bridge reports offline or the client loses the broker for 30 s; movement as per-axis gyro RMS (raw ÷ 131 °/s) and gravity-mitigated dynamic acceleration (per-axis batch-mean-removed `accel_x/y/z` RMS and orientation-invariant `accel_dyn_g` from raw ÷ 16384 `g`), plus motion episodes (`FINAL_END_REASONS` / timeout, `duration_ms`), IMU availability from `health_flags` bit 0, and `MOVEMENT_LOSS` counting, expiring a few seconds after the last batch and counting only while the chair reports occupied. `ChairClient.set_config()` is kept out of MVP.

The backend is the only camera owner and the single Pi edge program. The former standalone `raspberry_pi/` gateway has been removed. `HardwareRuntime` (selected by `HARDWARE_PROFILE=pi|laptop|none`) builds the parts from `backend/hardware/`: DHT11 (BCM4) and I2S microphone run as `SensorWorker`s only while the workspace is in hardware mode and feed the engine as the internal sources `pi_environment` and `pi_audio`; the camera feeds `vision`. The pan tracker (`PAN_TRACKING`) turns the continuous-rotation servo (hardware PWM, BCM13) toward the person using the local vision result. The engine never touches GPIO: a `BuzzerSink` listens to its events. MQTT carries only outbound `focusguard/system/event` plus the chair library's own traffic. Posture is `UNKNOWN` while the camera moves, and `lux_estimate` is an image-based estimate for display only. The whole backend is type-checked with pyright in strict mode.

## Runtime responsibilities

`backend/vision/service.py` owns camera capture, MediaPipe Tasks inference, monotonic video timestamps, calibration commands, classification, performance diagnostics and an optional in-memory preview. Its worker thread owns the native camera and model resources. Python's shared `backend/vision/posture.py` contains the accepted upper/full-body rules; there is no duplicated frontend classifier. A calibrated reference, confidence checks and temporal stabilization convert MediaPipe landmarks into the six FocusGuard labels.

The React frontend contains API types, controls and display formatting. It polls `/api/vision/status` every 500 ms while the camera panel is mounted, and sends explicit REST commands for input/start/stop/calibration/view/preview. Optional PC camera mode captures browser webcam JPEGs and streams one frame at a time to the same Python service. It performs no inference or posture calculation. It receives derived diagnostics without body landmark arrays. Backend preview is a separate, explicitly enabled MJPEG response with the skeleton drawn in Python; browser preview is local video.

The decision engine uses an injected clock to make sustained-duration rules, session accounting and staleness deterministic in tests. The camera adapter feeds observations into that engine in process. In demo mode it selects `pc_camera`; in hardware mode it feeds the `hardware_camera` vision source (the backend's own Picamera2 or OpenCV camera, shown as "Desk camera") alongside actual sensor metadata. Source or mode changes clear old evidence and separate session statistics.

Node.js 24 LTS and Vite 8 build React 19, strict TypeScript 6 and Tailwind CSS 4. TanStack Query manages server state; React Router handles navigation; Recharts shows trends; React Hook Form and Zod validate settings. FastAPI serves only `frontend/dist/` in production. Vite proxies API requests in development. Neither frontend builds nor runtime require MediaPipe browser SDK/WASM assets.

SQLite provides durable local history without extra services. The full stack mirrors derived conditions and events into InfluxDB/Grafana. Influx writes and cloud summaries run outside the control loop; outages do not replace known measurements with fabricated values. SQLite remains durable while the bounded in-memory Influx retry queue reports pending/dropped counts.

## Decision engine components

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

## Study Condition Score v2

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
- **Dashboard gives live context and historical evidence.** Overview shows presence, the score, the factors behind it and the unified **Chair motion (IMU)** card (gyroscope + dynamic acceleration). Analytics plots score, environmental readings, occupancy, camera labels, gyroscope rotation rate and dynamic acceleration across the selected range. Time series preserve gaps, and the score version identifies the applicable formula. There is no distance sensor, no light sensor and no lamp; `lux_estimate` is a camera-based display-only estimate.

## Boundaries and state

- **Modes:** observations, sessions and events carry their mode. Demo never sounds the buzzer, starts the Pi sensor readers or publishes system events. Mode switching ends the current session, stops its camera owner and clears readings.
- **Demo camera:** real Python camera posture replaces generated vision; chair, environment and the buzzer remain simulated. Simulated chair occupancy follows reliable camera presence. Stopped, uncalibrated, uncertain or stale camera data does not manufacture a healthy posture or an occupied desk. Simulation resumes only through explicit selection.
- **Capture ownership:** native capture directly started by the dashboard stops when that page is hidden or left. Merely observing a pre-existing headless camera does not give the browser ownership. PC camera mode temporarily releases native capture and owns an exclusive token-bound browser lease; off/disconnect restores the prior native running/idle profile and its separate numeric calibration. That restored pipeline becomes backend-managed and keeps running after navigation. Explicit global stop, simulation or workspace changes cancel the lease without restart. Hardware-only `VISION_AUTOSTART` supports continuous Pi operation without a dashboard.
- **Occupancy:** fresh chair occupancy controls current presence. Without it, presence comes from a confident camera person alone (there is no PIR). The Smart Chair is event-driven and deep-sleeps while vacant (silent up to its heartbeat interval, 900 s by default), so the adapter holds its last occupancy fact instead of applying `sensor_stale_seconds`. Temporary absence pauses after its grace interval, and prolonged absence ends the session.
- **Session timing:** sessions auto-start immediately (`0 s`) on fused presence when `auto_session` is enabled, while micro-sessions with `sitting_seconds < 60` are marked `reportable: false` so brief accidental sit-downs stay excluded from reportable/shared summaries without hiding live UI feedback. Active time, camera-fallback time (`camera_fallback_seconds`), continuous sitting, screen time, confirmed breaks (`confirmed_break_seconds`, combining manual breaks and automatic away-and-return pauses within `occupancy_end_minutes`, counting restorative breaks at `>= break_duration_seconds`), and silent sensor disagreement (`disagreement_seconds`) are tracked separately. When a session closes due to `absence_timeout`, the 15-min empty timeout tail is not counted in sitting or break durations and `window_end` snaps to `last_present_epoch`.
- **Warnings:** sustained observed conditions and per-rule cooldowns govern reminders. `POSTURE_WARNING` (`beeps=True`, `slouch_events`) fires only on sustained `SLOUCH`. `LEAN_WARNING` (`beeps=False`, `lean_warning_seconds`), `WARM_WARNING` (`beeps=False`, `> warm_warning_c` for `environment_warning_seconds`), and `HUMIDITY_WARNING` (`beeps=False`, `< 30%` or `> 70%` RH for `environment_warning_seconds`) emit silent hints without buzzing or counting slouches. `BREAK_REMINDER` folds in static-sitting context when the chair IMU is healthy and no motion episodes occurred in the current sitting run. Sensor disagreement is recorded silently in `disagreement_seconds` / quality metrics and never pops up an alert. Vision reliability gates posture alerts; camera failure does not disable independent environmental sensing.
- **Actuation:** the outputs are the bounded buzzer (two 0.12 s beeps for warning events flagged `beep`, hardware mode only) and the pan servo, which only tracks the person and is independent of rules; warnings require presence and fresh inputs. Both run in-process, so there is no command expiry, watchdog or acknowledgement; the software knows it played the beeps, not that they were audible.
- **Privacy:** No HTTP route accepts sensor metadata, and the JSON APIs reject image/audio/landmark payloads. The dedicated PC-camera WebSocket accepts same-origin, leased binary JPEG input only, capped at 512 KiB and 1280×960 before native decode. Browser capture is at most 640×480/10 FPS with one frame in flight. Python retains frames/points only in memory. Normal status JSON contains labels and derived geometry, with `landmarks: []`. Optional local MJPEG preview transmits images to the dashboard while enabled; no images are persisted, logged or sent to Bedrock.
- **Debugging:** terminal INFO logs report camera lifecycle, actual delegate, calibration, posture transitions/reasons and rate-limited FPS/inference timings. DEBUG adds numerical derived geometry without media.
- **AI:** consent and configured credentials are required for cloud summaries. Only aggregate session statistics enter the prompt. Local fallback is labeled; model output never controls an actuator.

## Raspberry Pi 5 and verification

The Python classifier and camera service can move from a PC to the supported 64-bit Pi environment without moving logic back into React. OpenCV handles USB cameras; Picamera2 handles a configured CSI/libcamera stack. CPU is the default inference delegate. A Pi 5 GPU does not guarantee compatibility with the installed MediaPipe GPU delegate; attempted GPU initialization falls back to CPU and reports what actually runs. Measure throughput on the assembled target hardware.

The extracted screenshot fixture and `python -m evaluation.evaluate_pc_posture` preserve reproducible classifier regression checks. Frozen-landmark replay, native MediaPipe re-extraction, live webcam behavior and physical sensor performance are separate forms of evidence. Passing one does not establish the others.

See [API reference](../backend/API.md), [Python camera setup](PC_CAMERA.md), [hardware deployment](HARDWARE.md), [verification record](VERIFICATION.md) and [evaluation protocol](../evaluation/README.md). Multi-desk identity, notifications, OTA updates, cloud synchronization and a trained advanced classifier remain extensions. The prototype has one configurable study workspace.
