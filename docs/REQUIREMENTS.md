# FocusGuard requirements and delivery boundaries

The source design is [FocusGuard_Privacy_Aware_Smart_Study_Desk.md](../FocusGuard_Privacy_Aware_Smart_Study_Desk.md). Its examples are project inputs. Configurable thresholds are engineering defaults for observable desk conditions. The hardware sound level is uncalibrated dBFS and requires validation on the assembled desk.

This repository delivers a software prototype with a deterministic sensor simulator and integration code for the real desk hardware (Smart Chair plus the Pi's in-process DHT11, microphone, camera, buzzer and pan servo). The simulator makes the full decision flow reviewable without attached devices. It is not evidence of sensor accuracy, Raspberry Pi inference speed, electrical behavior, or a completed physical deployment.

## Traceability

| Source sections | Requirement | Prototype behavior / verification |
|---|---|---|
| 4, 33 | Privacy and edge-first operation | Decisions run locally. Camera integration publishes derived pose metadata; no frame/audio upload is required for FocusGuard. The optional cloud summary receives aggregate session statistics. ParentSense adds three opt-in image paths during assignments only (whole-frame check photos, head included by owner decision, held in memory for the vision check; hand-in pages, evidence photos; see [ARCHITECTURE.md](ARCHITECTURE.md#6-where-data-lives)). Local summaries and monitoring remain available without cloud credentials. |
| 5–6, 38–41 | Distributed sensors, including I2C | The Smart Chair ([Okumans/chair](https://github.com/Okumans/chair): ESP32-C3 digital seat contact + MPU6050, ESP-NOW to an ESP32-S3 gateway and Pi bridge) reports seat occupancy and raw chair movement through the `chair_mqtt` library, which `backend/chair.py` runs in hardware mode. The former Node A (FSR, ToF, optional MPU-6050) is removed, so no distance hardware remains. There are no separate ESP32 sensor nodes and no PIR. The Raspberry Pi carries the desk sensors: a DHT11 (temperature, humidity) on BCM4 and an I2S microphone reporting uncalibrated dBFS, both read in-process by the backend (`backend/hardware/`) in hardware mode. Hardware installation and calibration are required to validate actual readings. |
| 7, 13, 15, 18 | Physical outputs and direct vision effect | The only physical outputs are a bounded buzzer and a camera pan servo; there is no lamp or fan. Temporally sustained posture and noise conditions create warning events; in hardware mode the backend beeps the buzzer itself. The pan servo turns the camera to keep the user centred, and posture is `UNKNOWN` while it moves. A simulated warning is not physical actuation. |
| 8, 11, 26 | Occupancy and automatic sessions | Multiple presence signals drive present/away/empty states, active versus paused session time, break reminders, and inactivity termination. Stale sensor state must not masquerade as fresh evidence. |
| 9 | Local pose estimation | OpenCV/MediaPipe integration derives posture categories and inference FPS locally. Camera mounting, model assets, visibility thresholds, and personal geometry require calibration. The dashboard's simulated pose is illustrative, not a video stream. |
| 9.5, 17 | Temporal filtering and cooldowns | A single abnormal sample does not trigger a posture warning. Sustained violations create events; cooldowns suppress continuous repetitions. Empty desks, unavailable vision, and unobserved gaps suppress pose-based warnings. |
| 10 | Viewing distance and fusion | Not met by a distance sensor: the desk has none, so there is no distance rule. Forward lean toward the screen is detected by the camera as the `LEAN_FORWARD` posture and warned through the posture rule. |
| 12 | Eye-break assistance | A configurable reminder is based on session duration; the system does not inspect eye health or prove that a person looked away. |
| 13–15 | Environment monitoring | Noise level (dBFS), temperature, and humidity are ingested. There is no light or pressure sensor; the dashboard's light level is an estimate from the camera image, display only, outside the score. The Pi reads the DHT11 and microphone in-process. Binary occupancy gates scoring and warnings. The microphone is reduced to a numeric level on the Pi. |
| 16 | Study Condition Score | [Score v2](ARCHITECTURE.md#92-study-condition-score-v2) weights posture 35%, noise 30%, temperature 20%, and humidity 15%. An occupied desk and at least 50% available weight are required. The dashboard displays the available weight. |
| 19 | Session interpretation | Structured aggregate statistics support an optional external AI summary. Credentials are server-side. Provider failure uses a local explanation and never controls an actuator. |
| 20 | MQTT, at least three topics | Only the system event topic remains on MQTT, published outbound by the backend; the design's gateway and actuator topics were replaced by in-process Pi sources. Chair data uses the Smart Chair's own MQTT 5 contract, consumed only through `chair_mqtt`. |
| 21–22 | Local server and time-series history | FastAPI is the design document's code-first server alternative. SQLite preserves the standalone prototype's timestamped history; the deployment stack supplies Mosquitto and InfluxDB, which receives a copy of the readings. Historical monitoring is shown in the Console's My history page, read from SQLite (`/api/history/buckets`). These external services require separate startup and integration configuration. |
| 23 | Current and historical dashboard | The Student Console shows desk conditions, occupancy, score, devices, session state, events, and history. Simulated values are labeled. API history/export supports examination outside the interface. |
| 24–25 | Timeline and event heatmap | The Console's My history page uses timestamped samples and events from SQLite and shows condition score, humidity, noise, warning and event history, and sensor details (occupancy, score coverage, gyroscope, camera speed). Views are empty until observations are collected. |
| 27, 42–43 | Advanced and stretch scope | Adaptive reminders use an explicit heuristic: when enabled and the current condition score is below 60, the sitting-reminder interval becomes 80% of its configured value. It does not learn a user's habits. Other included features and remaining extensions are documented below. |
| 30–31 | Quantitative and qualitative evaluation | Deterministic tests validate decision behavior. The evaluation tools accept measured posture labels, FPS and latencies; no hardware performance results are prefilled. The demo includes low-confidence/offline failure cases. |
| 32–33 | Failure handling and deployment security | Camera/broker/AI availability must be visible; core local monitoring remains independent of cloud AI. Keep the development API and broker on a trusted network and configure authentication before a shared deployment. |
| 34, 37, 47–51 | Presentation and success criteria | Demo instructions connect occupancy, sensing, rules, actuation, history, AI, and failure handling. SDG 3/4/9 are intended motivations, not proven health/education outcomes. Market comparison and a recorded project video require the team's own evidence. |

## MQTT contract

| Topic | Allowed content | Owner |
|---|---|---|
| `focusguard/system/event` | Warning/reminder type, severity, timestamp (hardware-mode events only) | Decision engine |

The design document's `focusguard/gateway/*`, `focusguard/actuator` and `focusguard/config` topics (historical) are not implemented: the Pi's DHT11, microphone, camera, buzzer and servo run in the backend process. Chair occupancy and movement are not FocusGuard topics: the Smart Chair publishes on its own `smartchair/v1/...` namespace through its Pi bridge, and FocusGuard must use `chair_mqtt.ChairClient` rather than subscribing to it.

Image bytes, video, recordings, and speech transcripts never leave the Pi process. The engine uses freshness checks; retaining a previous pose value must not make an offline camera look healthy.

## What must be validated on real hardware

1. Bring up the Pi hardware (DHT11, I2S microphone, buzzer, pan servo; see `docs/HARDWARE.md`) and the Smart Chair (per the Smart Chair repository's documentation), and verify the sensor types, supply voltage, ground, and readings against references.
2. Mount the camera, install the pose model, and label independent examples of all five posture states, including failure cases.
3. Verify that a sustained pose violation sounds the buzzer (two short beeps) in hardware mode, and that the pan servo follows the user and stops when they are centred and stays within its mechanical limits.
4. Start the local broker and time-series deployment. Confirm the Pi's environment and vision readings and chair data through `chair_mqtt` are logged and visible in the Console's My history page.
5. Measure accuracy/precision/recall/F1 on held-out labels, FPS on the named Pi and camera configuration, and end-to-end detection-to-actuation latency. Report trial count, units, setup, and failures.
6. Configure the chosen AI provider and demonstrate a generated summary of aggregate statistics. Disconnect the provider and show monitoring continues.
7. Produce the commercial comparison, SDG discussion, project presentation, and recorded end-to-end demo.

## Optional scope and remaining extensions

The prototype includes configurable thresholds, screen/sitting reminders, an explainable score, session history, and summary integration where exposed by its API/UI. These are software features until the relevant device/provider is configured.

The design's face-free identity/card flow, mobile push notifications, advanced learned posture classifier, anomaly detection, multi-desk/multi-user tenancy and OTA chair-firmware configuration are future extensions. Cloud synchronization is built as ParentSense (assignments, reports and the Guardian Portal on AWS; see [ARCHITECTURE.md](ARCHITECTURE.md)). A configurable threshold is not an automatically learned personalized threshold. The implemented adaptive reminder is the simple score-based rule above; the design's richer long-term behavior adaptation remains an extension. A live aggregate dashboard is not evidence of a medical or productivity benefit.

## Code and verification map

| Concern | Implementation | Behavioral checks |
|---|---|---|
| Rules, occupancy, score, sessions, overrides | [backend/engine.py](../backend/engine.py) | [tests/test_engine.py](../tests/test_engine.py) |
| Durable local readings, sessions, settings, events | [backend/storage.py](../backend/storage.py) | Engine restart/persistence tests and API history/export tests |
| HTTP API, validation, WebSocket, CSV | [backend/main.py](../backend/main.py) | [tests/test_api.py](../tests/test_api.py) |
| MQTT, InfluxDB, Gemini fallback | [backend/integrations.py](../backend/integrations.py) | [tests/test_integrations.py](../tests/test_integrations.py) checks mode isolation, forwarding, and line protocol; API tests mock the summary boundary. Live services still require deployment checks. |
| React / TypeScript / Tailwind dashboard and simulator controls | [frontend/](../frontend/) | TypeScript, ESLint, Vitest / React Testing Library, production build and same-origin HTTP checks; visual browser review is separate |
| Smart Chair | [Okumans/chair](https://github.com/Okumans/chair) v1.2, `chair-mqtt` release wheel (uv) | Tested in its own repository; FocusGuard's `ChairClient` adapter is covered by [tests/test_chair.py](../tests/test_chair.py) and, with a local Mosquitto, [tests/test_chair_broker.py](../tests/test_chair_broker.py). No physical chair was exercised |
| In-process Pi hardware, pan tracking, buzzer | [backend/hardware/](../backend/hardware/), [backend/hardware_runtime.py](../backend/hardware_runtime.py), [backend/sinks.py](../backend/sinks.py) | Fake-device unit tests ([tests/test_hardware_runtime.py](../tests/test_hardware_runtime.py), `tests/test_hw_*.py`, [tests/test_vision_tracking.py](../tests/test_vision_tracking.py), [tests/test_sinks.py](../tests/test_sinks.py)); posture debounce in [tests/test_posture.py](../tests/test_posture.py). No physical Pi hardware measured |
| Strict typing | `uv run --project backend --locked pyright -p backend` | Required check: 0 errors in strict mode |
| Broker and InfluxDB deployment | [infrastructure/compose.yaml](../infrastructure/compose.yaml) | Docker startup and live data queries required on the deployment host |
| Accuracy/F1, FPS, latency | [evaluation/](../evaluation/) | [tests/test_evaluation.py](../tests/test_evaluation.py) verifies known metrics, input validation, and synthetic provenance. Real measurements and ground-truth labels remain required. |

Run `python -m unittest discover -s tests -v` after installing the backend dependencies. The tests use an isolated in-memory store, explicit engine timestamps, disabled broker/time-series adapters, and a mocked AWS client. They never operate a physical output or contact an AI service.

## Evidence policy

- Values produced by demo scenarios are synthetic and must remain labeled as such in screenshots or a presentation.
- Passing software tests supports the rules covered by those tests; it does not establish physical performance.
- An integration being supplied in code means it is available to configure, not that an external service or sensor was reached during development.
- Evaluation reports must be computed from supplied observations. Do not invent accuracy, FPS, latency, costs, battery life, or health outcomes.
