# FocusGuard local API and decision rules

The backend uses Python 3.11+ (Python 3.13 on the Pi), FastAPI, SQLite and Paho MQTT, with optional Google Cloud Gemini. It is type-checked with pyright in strict mode (`uv run --project backend --locked pyright -p backend` must report 0 errors). Start it from `backend/`:

```sh
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

To launch from another directory, add `--project /path/to/focusguard/backend` after `uv run`. Copy `backend/.env.demo.example` (laptop simulator) or `backend/.env.example` (Pi desk: hardware mode, local Mosquitto, Smart Chair) to `backend/.env` to override defaults. Shell and service-manager environment variables take precedence. Relative database, frontend, model, and calibration paths resolve from `backend/`.

Interactive API documentation is at `/docs`. Build the dashboard with `npm ci` and `npm run build` from `frontend/`. FastAPI serves `/` from `frontend/dist/` by default. When the build is absent, `/` returns HTTP 503 with setup instructions and `/api` routes remain available.
The default is **demo mode**, with explicitly simulated readings generated live.
There are no fabricated past sessions or benchmark measurements. Switch to hardware
mode in the dashboard or set `FOCUSGUARD_MODE=hardware` to use the Pi's hardware readers and the chair.
Never run two API processes against the same Pi hardware: use one Uvicorn worker.

## Routes

HTTP request bodies are JSON. The dedicated PC-camera WebSocket accepts binary JPEG frames as described below. Unknown values, invalid ranges,
raw image/audio fields, invalid booleans, and nonfinite numbers are rejected with
HTTP 422. Unknown sessions return 404. Browser controls require the same origin as the API (cross-origin writes 403).
No authentication is configured in this prototype; use the loopback default or
a trusted LAN with an authenticated reverse proxy. Broker credentials stay server-side.

| Method | Path | Request / response |
| --- | --- | --- |
| GET | `/api/state` | Current state described below |
| GET | `/api/history?minutes=60&limit=3600` | Time-ordered live points, `minutes` 1–43200, `limit` 1–10000 |
| GET | `/api/sessions?limit=200&reportable_only=false` | Newest sessions first, including active session snapshot; limit max 1000; `reportable_only=true` excludes `< 60 s` micro-sessions |
| GET | `/api/sessions/{id}` | One stored session |
| GET | `/api/history/buckets?edges=3600&edges=7200&edges=10800` | Samples aggregated between consecutive epoch-second edges, oldest first. Returns sample count, sensor means and peak noise, occupancy and good posture shares, and seconds covered and seated. Missing fields are `null`. Send 2–32 ascending edges spanning at most 31 days. |
| GET | `/api/events?limit=200&since=<epoch seconds>` | Newest events first; limit max 5000; `since` keeps only events at or after that time |
| GET | `/api/settings` | Flat settings object |
| PATCH | `/api/settings` | Partial flat settings; validates and persists atomically |
| POST | `/api/control` | `{ "action": "start" \| "pause" \| "resume" \| "end" \| "break" \| "finish_break" }` |
| POST | `/api/demo` | `{ "scenario": "normal" \| "slouch" \| "lean_forward" \| "lean_side" \| "movement" \| "noisy" \| "hot" \| "away" \| "camera_offline" \| "occluded" \| "network_offline" }` |
| POST | `/api/demo/vision-source` | `{ "source": "simulated" \| "pc_camera" }`; demo only, returns current state |
| GET | `/api/vision/status` | Python camera snapshot, derived observation and runtime diagnostics |
| POST | `/api/vision/input` | `{ "mode": "pc_camera", "view": "front" }` activates browser demo capture and returns a private `browserToken`; `{ "mode": "python_backend", "token": "..." }` restores prior backend profile |
| WebSocket | `/api/vision/pc-camera` | Same-origin binary JPEG input; protocols `['focusguard-pc', browserToken]`, JSON snapshot acknowledgement per frame |
| POST | `/api/vision/start` | `{ "camera_index": 0, "view": "front" }`; starts the camera attached to the backend |
| POST | `/api/vision/stop` | `{}`; stops capture and clears vision availability without selecting fake vision |
| POST | `/api/vision/calibrate` | `{}`; requests neutral calibration; 409 unless running. Not locked: it is allowed during an assignment and is never a violation |
| POST | `/api/vision/view` | `{ "view": "front" \| "side" }`; resets the neutral baseline when changed |
| POST | `/api/vision/preview` | `{ "enabled": true }`; explicit opt-in for local debug images, default false |
| GET | `/api/vision/preview.mjpeg` | Optional in-memory MJPEG stream; 409 while preview disabled; same-origin only |
| POST | `/api/mode` | `{ "mode": "demo" \| "hardware" }`; ends current session and clears source readings |
| POST | `/api/sessions/{id}/summary` | `{session_id,summary,summary_source,source,cloud_sent,aggregates,structured_summary,note}`; local fallback unless the user consents and Gemini is configured |
| GET | `/api/health` | Adapter health strings and pending Influx point count |
| GET | `/api/metrics` | Actual observed FPS, accepted/rejected-reading counts, ingestion latency mean/p95 (only for sources that send an ISO timestamp; in-process sources send none, so it is null), warning counts; unknown posture accuracy remains null |
| GET | `/api/evaluation` | Alias of `/api/metrics`; ground truth metrics come from evaluation tools |
| GET | `/api/export?kind=history&minutes=1440` | CSV download; `kind=history\|sessions\|events`; spreadsheet formula text escaped |
| WebSocket | `/api/live` | State snapshot every second; same-origin browser connections |

History rows contain `timestamp, score,
temperature_c, humidity_percent, posture,
person_detected, vision_available, mode, vision_source, occupied, fps, vision_confidence,
buzzer, session_active, session_seconds`, plus `score_version`,
`score_coverage_percent`, `occupancy_input`, `noise_dbfs`, `gyro_x`, `gyro_y`, `gyro_z`, `accel_x`, `accel_y`, `accel_z`, and `accel_dyn_g`.
`occupancy_input` preserves the numeric `0`/`1` chair occupancy, with null for unavailable readings.
`occupied` remains the boolean used by session rules. The desk has no distance sensor, so there is no distance field.
Timestamps are ISO 8601 UTC, not the browser's display timezone. History is sampled
at most once per second and retained locally for 30 days. Events and sessions stay
available until the local database is removed by its owner. The CSV routes cap
exports to 10000 history points, 1000 sessions, or 5000 events per request.
History, sessions, events and CSV export accept an optional `mode=demo|hardware`
query to filter at the database boundary. Every event carries its source mode,
and `/api/state` includes only current-mode events.
History points, sessions and events also contain `vision_source` and `vision_input` (`python_backend|pc_camera`, null for simulation). Camera input changes split live-camera sessions and clear sustained evidence.

## Python camera processing

The browser controls and views a Python pipeline. Default input captures the camera attached to the
backend machine. Optional demo PC-camera input transports the browser webcam's JPEG frames to Python. Python runs MediaPipe, calibrates and classifies posture, then feeds
derived metadata directly into the engine. From `backend/`, use
`uv run --locked --extra vision python -m backend.vision.model --download` to
install the optional stack and verify the model. Include `--extra vision` when
running the API with camera support.
Native dependencies are imported lazily; the normal simulator works without them.

`POST /api/vision/start` accepts an integer `camera_index` from 0 through 16
(default 0) and `view: front|side` (default front). It returns a snapshot while
startup can continue asynchronously; poll status to observe running or error.
Starting an already active identical configuration is idempotent. Stop before
changing the camera index; a conflicting owner/configuration returns 409. Control
operations are serialized and camera/model/classifier resources have one worker
owner. Native initialization failures appear in the snapshot and terminal logs.

In demo mode, Start selects `pc_camera`; chair, environment and the buzzer
remain explicitly simulated. Simulated chair presence follows fresh
reliable camera presence, rather than manufacturing occupancy from unavailable
vision. In hardware mode, direct Python camera observations feed the `vision` source (reported as `vision_source: hardware_camera`)
alongside the in-process Pi sensors. A mode change stops the old capture and clears evidence.
The backend is the only camera owner.

`GET /api/vision/status` and every successful camera control return this shape:

```json
{
  "status": "running",
  "error": null,
  "message": "Local Python camera processing on CPU. Calibrate while sitting upright.",
  "delegate": "CPU",
  "inputMode": "python_backend",
  "cameraIndex": 0,
  "view": "front",
  "fps": 14.7,
  "inferenceMs": 22.5,
  "frames": 120,
  "updatedAt": "2026-10-24T01:00:00+00:00",
  "previewEnabled": false,
  "observation": {
    "type": "result",
    "landmarks": [],
    "people": 1,
    "fps": 14.7,
    "inferenceMs": 22.5,
    "width": 640,
    "height": 480,
    "result": {
      "posture": "GOOD",
      "candidate": "GOOD",
      "personDetected": true,
      "confidence": 0.92,
      "geometry": {},
      "calibration": {"status": "ready", "frames": 30, "required": 30},
      "reason": "tracking_upper_body"
    }
  }
}
```

Status is `idle|loading|running|stopped|error`. Delegate is the actual `CPU|GPU` or
null before initialization. Observation is null when no current result exists;
geometry is null when unusable, otherwise a derived numerical diagnostic object.
No raw normalized/world landmark arrays are exposed (`landmarks` is always empty).
The panel polls at 500 ms; inference and engine updates do not wait for a browser.
Posture is classified before calibration (zero-cal): a confident label reaches the engine with its confidence, and the model's 0.55 floor still turns a weak one into UNKNOWN. Calibration runs in Python over reliable upright frames and sharpens the result. Changing view resets
that baseline. Confidence measures landmark reliability, not benchmark accuracy.

Front upper-body geometry optionally adds `headLevelRatio`, `shoulderLevelRatio`, `neckDepthRatio`, `neckHeightRatio3d`, `neckInclinationDeg` and `neckDepthSource:world|normalized|null`. The camera-relative levels and shoulder-relative Z/Y neck geometry are compared against the same personal reference; they are not camera-distance measurements. Previously saved v1 calibrations still load but need fresh upright calibration to populate these fields. `result.subject` contains `{index,ambiguous,detected,reason}`; `observation.people` remains the raw detection count. Clear foreground selection can coexist with small/cropped background detections. Similar-size or large unreliable competing bodies remain ambiguous, and `ambiguous_people` reflects that selection uncertainty instead of simply the raw count. No coordinates are included in this selection diagnostic. See [camera logic and limits](../docs/PC_CAMERA.md).

### Browser PC-camera input and restoration

When body geometry is unusable, a calibrated pronounced head bow can report SLOUCH with `trackingMode:head_only` and reason `tracking_head_bow`. `geometry.headBow` contains derived ear-line-relative face ratios and reliability, never coordinates. Body fields `headHeightRatio,headOffsetRatio,torsoAngleDeg,shoulderAngleDeg` are null. This path requires seven high-confidence face points and corroborating personal pitch changes. Its public output is SLOUCH or UNKNOWN, including while settling; a previous GOOD/forward label is not presented as head-only evidence. A saved baseline without `headBow` needs recalibration before this fallback is available.

New known labels still require 600 ms of stable evidence. One uncertain crop/tracking frame always outputs UNKNOWN with zero metadata confidence. Only an already confirmed label can recover after two subsequent reliable matching frames within a bounded 300–800 ms interval from the last confirmation. Repeated uncertainty, a conflicting candidate, absence, ambiguity, calibration/reset, or timestamp discontinuity clears this recovery; it never creates a new label faster.

`POST /api/vision/input` with `mode:pc_camera` is demo-only (409 in hardware workspace). It releases native capture before browser permission is requested and reserves an exclusive in-memory lease. The response contains `browserToken`; normal status/state never exposes it. `view` is optional, defaulting to the current view. Another activation returns 409 while a lease exists.

Connect `/api/vision/pc-camera` with WebSocket subprotocols `['focusguard-pc', browserToken]`; the server selects `focusguard-pc`. No query token is accepted. Origin must exactly match the dashboard host and HTTP/HTTPS scheme. Send complete binary JPEG frames only, maximum 512 KiB and 1280×960/1,228,800 pixels. Headers/dimensions are checked before native decode. Each accepted frame receives a derived `VisionSnapshot` JSON acknowledgement. The frontend keeps one frame in flight; Python also bounds the input queue. Client timestamps, labels and landmark arrays are not accepted. Invalid input closes the connection and restores native input.

`POST /api/vision/input` with `mode:python_backend` and the owning `token` stops browser capture and restores the previous native camera index, view, preview and numeric calibration. Native capture resumes only if previously loading/running. A previous idle/stopped selection stays idle. Browser calibration is separate and never overwrites native `CALIBRATION_FILE`. A wrong/missing token returns 409 while PC mode is active; repeated off after restoration is harmless. Permission failure, browser cleanup and socket disconnect use the same restoration path. An unattached lease expires after 45 seconds; an attached idle socket after 10 seconds. First model initialization gets a bounded longer inference wait.

Explicit `/api/vision/stop`, workspace changes or selecting simulated vision cancel the lease without reopening the prior camera. Starting native capture directly during an active browser lease returns 409. `inputMode` is `python_backend|pc_camera`; both routes retain all inference/calibration in Python. Frame transport is memory-only and is never written to SQLite/Influx/logs or cloud AI. State privacy fields report `video_upload:true` and `camera_frame_transport:browser_to_python` during PC transport, with `cloud_video_upload:false` in both modes.

The optional preview is a separate privacy boundary. `POST /api/vision/preview`
with `enabled:true` enables server-rendered JPEG frames with skeleton/label text.
Only then can `GET /api/vision/preview.mjpeg` return the local stream. It is
same-origin restricted, no-store, and ends when capture stops or preview is
disabled. Frames are held in memory and are not persisted or forwarded to cloud
AI. Default monitoring needs only metadata. A camera started by the dashboard is
stopped when it leaves/hides; observing an existing headless pipeline does not
make navigation stop it. Hardware-only `VISION_AUTOSTART` supports continuous
capture independently of any browser.

Stop makes camera input unavailable and never silently resumes generated vision.
In demo mode, `POST /api/demo/vision-source` with `source:simulated` explicitly
stops local capture and restores simulation. Source changes split sessions;
history, sessions, events and CSV preserve `vision_source`. With PC vision
selected, scenario inputs are limited to `normal`, `noisy`, `hot`, `movement`, and
`network_offline` so synthetic postures cannot overwrite observed camera data.
Stopped/expired input yields `UNKNOWN` and null engine FPS. Explicit available
`NO_PERSON` remains distinct from unavailability. `sensor_stale_seconds` controls
engine freshness (default 15 seconds).

Pose metadata reaches the engine only from the Python vision service;
no HTTP route or MQTT topic accepts external sensor or pose metadata. `POST /api/telemetry` no longer exists.

See [PC_CAMERA.md](../docs/PC_CAMERA.md) for installation, labels, terminal logs,
model provenance and PC/Pi limitations.
## State shape

```json
{
  "mode": "demo",
  "vision_source": "simulated",
  "vision_last_seen": "2026-10-24T01:00:00Z",
  "now": "2026-10-24T01:00:00Z",
  "running": true,
  "scenario": "normal",
  "occupancy": "USER_PRESENT",
  "sensors": {
    "occupied": 1,
    "noise_dbfs": -48.0,
    "gyro_x": 0.2, "gyro_y": -0.1, "gyro_z": 0.3,
    "accel_x": 0.008, "accel_y": 0.004, "accel_z": 0.01, "accel_dyn_g": 0.01,
    "temperature_c": 25.4, "humidity_percent": 53,
    "person_detected": true, "posture": "GOOD",
    "confidence": 0.94, "fps": 18.8, "vision_available": true
  },
  "score": {
    "version": 2, "total": 100, "status": "GOOD", "coverage_percent": 100,
    "minimum_coverage_percent": 50,
    "components": {"noise": 100, "temperature": 100, "humidity": 100, "posture": 100},
    "weights": {"noise": 0.30, "temperature": 0.20, "humidity": 0.15, "posture": 0.35},
    "contributions": {"noise": 30, "temperature": 20, "humidity": 15, "posture": 35}
  },
  "session": {"id": "example", "state": "ACTIVE", "elapsed_seconds": 0,
    "sitting_seconds": 0, "breaks": 0, "good_posture_percent": null, "average_score": null},
  "actuators": {"buzzer": false},
  "devices": [{"id": "chair", "name": "Smart Chair", "status": "online", "last_seen": "2026-10-24T01:00:00Z", "simulated": true}],
  "hardware": {
    "profile": "pi",
    "parts": {
      "servo": {"status": "ok", "error": null},
      "buzzer": {"status": "ok", "error": null},
      "dht11": {"status": "ok", "error": null},
      "mic": {"status": "unavailable", "error": "no input device matches"}
    },
    "tracking": {"enabled": true}
  },
  "vision_runtime": {"status": "running", "trackerState": "CENTERED", "cameraMoving": false},
  "events": [{"id": "example", "event_type": "SESSION_STARTED", "severity": "info", "message": "Study session started.", "timestamp": "2026-10-24T01:00:00Z"}],
  "settings": {}, "rules": [],
  "privacy": {"video_upload": false, "audio_recording": false, "cloud_ai_consent": false},
  "health": {"mqtt": "demo", "influxdb": "not_configured", "ai": "consent_required", "storage": "local_sqlite", "vision": "online", "service": "running", "chair": "disabled"}
}
```

`session` is null when no session exists. Session states are `ACTIVE`, `PAUSED`,
`BREAK`, and historical `ENDED`. Additional statistics include `started_at`,
`ended_at`, `window_end`, `last_present_epoch`, `last_present_at`, `mode`,
`continuous_sitting_seconds`, `longest_sitting_seconds`, `confirmed_break_seconds`,
`camera_fallback_seconds`, `disagreement_seconds`, `reportable` (`sitting_seconds >= 60`),
`wall_seconds`, `duration_seconds` (active elapsed time), `sample_count`,
`average_temperature`, `slouch_events`, `score_version`,
`average_score_coverage_percent`, `summary`, `summary_source`,
`structured_summary` (time-weighted environment, posture ratios/entropy,
movement episodes/RMS/coverage, sensor disagreement ratio, and 4-part SCI),
plus weighted integrals used for accurate session aggregation.
Active snapshots also expose break and eye-break countdowns.
`hardware.parts.*.status` is `ok`, `stand_in` (a logging stand-in replaces the real device, for example on a laptop), `unavailable` (it failed to start; `error` says why) or `disabled` (`HARDWARE_PROFILE=none` or hardware mode off). `hardware.profile` is `pi`, `laptop`, `none` or the unresolved value when the layer failed to import. The simulator state has no `actuator_ack` and devices carry no `topic`. `vision_runtime.trackerState` is `IDLE`, `TRACKING`, `SETTLING`, `CENTERED`, `LOST` or null, and `cameraMoving` is true while the pan servo moves; posture is `UNKNOWN` and `lux_estimate` is null then. `lux_estimate` is a camera-based estimate (0–100000, display only, null on the OpenCV camera) and is never a sensor reading.

`vision_source` is `simulated`, `pc_camera` or `hardware_camera` (the backend's own hardware camera; older builds called it `gateway`, and opening an older SQLite database migrates stored samples, sessions and events to `hardware_camera` once (SQLite `PRAGMA user_version` 0 → 1; Influx is not migrated, see below), along with the session `end_reason` `gateway_restart` → `backend_restart`); `vision_last_seen` is
the latest vision receipt timestamp or null. Vision device entries also expose
`source`, and their `simulated` flag is false for a PC camera. Metrics report the
current `vision_source` and measured camera FPS separately from synthetic inputs. `/api/state` also contains `vision_runtime` with camera status, actual delegate, camera index, view and preview-enabled state.

Missing or stale numeric values are `null`. Missing posture is `UNKNOWN`. The
score is calculated while `sensors.occupied` is `1` — or during camera fallback
when `sensors.occupied` is `null` and fused presence is `true` (a confident,
unambiguous single camera person) — and observations cover at least
50% of the configured weight. Components are each 0–100. `coverage_percent` reports
the weight of available components. `contributions` reports each available
component's share of the total after normalizing by available weight. A desk
with `occupied: 0` has status `EMPTY` and `total: null`. Missing occupancy without
confident camera presence (`occupied: null`, `present: false`) or insufficient
coverage yields `UNAVAILABLE` and `total: null`. See the [score design](../docs/ARCHITECTURE.md#study-condition-score-v2).

## Default settings

| Key | Default | Accepted range |
| --- | ---: | --- |
| posture_warning_seconds | 30 | 1–600 |
| lean_warning_seconds | 180 | 1–1800 |
| noise_warning_seconds | 10 | 1–600 |
| environment_warning_seconds | 120 | 1–1800 |
| warm_warning_c | 30 | 15–50 |
| warning_cooldown_seconds | 60 | 1–3600 |
| break_interval_minutes | 45 | 0.1–180 |
| eye_break_interval_minutes | 20 | 0.1–120 |
| break_duration_seconds | 120 | 5–1800 |
| occupancy_pause_seconds | 15 | 1–300 |
| occupancy_end_minutes | 15 | 0.5–240 |
| sensor_stale_seconds | 15 | 2–300 |
| noise_warning_dbfs | -20 (provisional) | -90–0 dBFS; revisit after re-baselining the uncalibrated microphone |
| quiet_dbfs | -50 (provisional) | -90–0 dBFS, must be below noise_warning_dbfs; the noise score is full at or below it and falls to 0 over 30 dB. A saved database whose warning level is at or below the new default is migrated on load by moving `quiet_dbfs` under it |
| confidence_min | 0.6 | 0.1–1 |
| auto_session | true | boolean |
| adaptive_reminders | true | boolean |
| buzzer_enabled | true | boolean |
| cloud_ai_consent | false | boolean |

`weights` requires all four keys and must sum to one. The defaults are
`{"noise":0.30,"temperature":0.20,"humidity":0.15,"posture":0.35}`.
Saved settings keep only known keys; saved weights with other components fall back to these defaults.

Audible posture warnings (`POSTURE_WARNING`, `beeps=true`, incrementing `slouch_events`)
require sustained `SLOUCH` only. Sustained `LEAN_FORWARD` or `LEAN_LEFT_RIGHT`
for `lean_warning_seconds` emits a silent `LEAN_WARNING` hint (`beeps=false`, never
incrementing `slouch_events`). Sustained warm temperature (`temperature_c > warm_warning_c`)
or out-of-band humidity (`< 30%` or `> 70%`) for `environment_warning_seconds` emit silent
`WARM_WARNING` / `HUMIDITY_WARNING` comfort hints (`beeps=false`). Noise warnings use
`noise_warning_dbfs` and `noise_warning_seconds`.
Each rule has an independent cooldown and
records a warning event; in hardware mode the buzzer beeps twice (0.12 s each) for events flagged `beep`. The rules array exposes elapsed,
threshold and cooldown seconds to explain the behavior. A stale camera or long
unobserved hardware tick gap resets posture evidence.

Fresh chair `occupied` has priority for session and warning rules. In its
absence, presence rests on a confident fresh camera person detection alone (there
is no PIR). Absence stops warnings immediately, pauses after the absence
grace (`occupancy_pause_seconds`), resumes an automatically paused session on return
(adding the away interval within `occupancy_end_minutes` to `confirmed_break_seconds` and
incrementing `breaks` when `>= break_duration_seconds`), and ends after the
configured absence timeout (`window_end` snaps to `last_present_epoch`, excluding the
empty timeout tail from sitting and break durations). Manual pause remains paused.
Manual end suppresses a new automatic session until the user leaves or explicitly starts another.
Sessions start immediately (`0 s`) on fused presence when `auto_session` is enabled, and
sessions with `sitting_seconds < 60` are flagged `reportable: false` for summary/sharing filters.
Sensor disagreement (`occupied == 0` with a confident single camera person, or `occupied == 1`
with `NO_PERSON`) accumulates silently in `disagreement_seconds` and quality metrics without
popups.

Active seated time excludes pauses, breaks, and unobserved stale intervals.
Movement-break completion (`finish_break`) adds the actual duration to `confirmed_break_seconds`
and resets continuous sitting only after the configured duration; ending early does not create
a fictitious restorative break. A long actual absence also resets sitting and screen counters.
`BREAK_REMINDER` folds in static-sitting context when the chair IMU is healthy and no motion
episodes occurred during the current continuous sitting run. Eye breaks use a separate
screen timer. When enabled, adaptation brings a movement reminder 20% earlier
while the current project score is below 60.

There is no lamp or fan, so no automatic or manual output rules exist beyond the
bounded warning buzzer. These are configurable engineering rules, not universal medical thresholds or a measure of mental focus.

## Hardware, database and AI configuration

| Environment variable | Default / purpose |
| --- | --- |
| FOCUSGUARD_MODE | `demo` or `hardware` |
| FOCUSGUARD_DB | `data/focusguard.sqlite3` relative to `backend/`; `/app/data/focusguard.sqlite3` in Docker |
| FOCUSGUARD_FRONTEND_DIST | `../frontend/dist` relative to `backend/`; override with an absolute or backend-relative path |
| VISION_AUTOSTART | `false`; true starts direct camera capture at startup in hardware mode only |
| CALIBRATION_FILE | Optional local numeric baseline file. Restore only when schema/view validate; save atomically after explicit calibration completes. Absent means memory-only calibration |
| HARDWARE_PROFILE | `pi` uses the CSI camera (Picamera2) and the real DHT11, microphone, buzzer and servo; `laptop` uses the OpenCV camera with logging stand-ins; `none` disables the whole hardware layer. Auto-detected from `/proc/device-tree/model` when unset |
| PAN_TRACKING | `0` or `1`; default on only for `pi` with a working servo, never with a stand-in servo |
| CAMERA_ROTATE / CAMERA_FULL_FOV / CAMERA_SENSOR_MODE | `0` (or `180`) / `1` / unset (`WxH`); Pi camera options, see the hardware guide |
| SERVO_INVERT / SERVO_NEUTRAL_TRIM / SERVO_SPEED | `0` / `0.0` / `0.08`; servo direction, stop-point trim and pulse speed |
| MIC_DEVICE | Microphone name or index; default matches common I2S names |
| CAMERA_INDEX / CAMERA_VIEW | `0` / `front` for headless autostart; dashboard Start supplies its own choices |
| CAMERA_WIDTH / CAMERA_HEIGHT | `640` / `480` capture request; actual dimensions depend on the driver |
| VISION_DELEGATE | `cpu` default; `gpu` or `auto` attempts GPU with logged CPU fallback |
| POSE_MODEL | Optional local model path; checked against the pinned SHA256 |
| DESK_PHONE_IN_HAND_MIN_SCORE / DESK_PHONE_AGREEMENT_WINDOW / DESK_PHONE_AGREEMENT_MIN_HITS | `0.20` / `6` / `5`; the phone-in-hand hint for activity checks needs a full window of samples (at least 0.5 s apart, dropped when more than 1.5 s apart, so a Pi below about 0.7 samples/s never fires it), this many hits, and the latest two both hits. **Unmeasured defaults**: no false-positive rate exists yet |
| FOCUSGUARD_LOG_LEVEL | `INFO`; `DEBUG` adds derived geometry; also accepts WARNING, ERROR, CRITICAL |
| MQTT_ENABLED | `false`; true enables the outbound event bridge |
| MQTT_HOST / MQTT_PORT | `127.0.0.1` / `1883` |
| MQTT_USERNAME / MQTT_PASSWORD | Optional broker credentials; never returned to browser |
| MQTT_TLS | `false`; true uses system trusted certificates |
| INFLUX_URL | Empty disables adapter; local stack uses `http://localhost:8086` |
| INFLUX_TOKEN | Server-side write token; required for adapter |
| INFLUX_ORG / INFLUX_BUCKET | `focusguard` / `focusguard` |
| GEMINI_SUMMARY_PROJECT | Google Cloud project ID for Gemini summaries. An empty value keeps summaries local. |
| AWS_REGION | `us-east-1`; use model's enabled region |
| AWS_PROFILE or standard AWS credential variables | Boto3 standard credential chain, server-side only |

The backend subscribes to no FocusGuard MQTT topics. Desk inputs are in-process sources: `vision` (camera), `pi_environment` (DHT11 `temperature_c` -40..85 and `humidity_percent` 0..100) and `pi_audio` (I2S microphone `noise_dbfs`, -200..0, at most 0), read by `backend/hardware_runtime.py` only in hardware mode, plus the chair below. The former `focusguard/gateway/*` topics, `focusguard/actuator`, `focusguard/config`, `actuator_state` and `focusguard/nodeB/environment` are removed.

Chair occupancy and movement are not MQTT telemetry of this API. The Smart Chair
([github.com/Okumans/chair](https://github.com/Okumans/chair)) publishes on its own MQTT 5 namespace through its Pi
bridge, and the backend must consume it only through the `chair_mqtt` library
(`ChairClient`, installed as the `chair-mqtt` uv dependency), which
`backend/chair.py` runs when `CHAIR_ENABLED=true` (see the hardware guide for the
`CHAIR_*` settings). The engine keeps two internal chair sources that no external
input can write: `backend.engine.CHAIR_SOURCE` (integer `occupied`
`0`/`1`, with diagnostic `imu_available`) and `CHAIR_MOVEMENT_SOURCE` (`gyro_x`, `gyro_y`, `gyro_z` in °/s plus gravity-mitigated dynamic `accel_x`, `accel_y`, `accel_z`, `accel_dyn_g` in `g`,
shown only while the chair reports occupied). The adapter feeds them through
`engine.ingest_internal(source, payload, now, captured=..., valid_until=...)`, tracks
motion episodes (`FINAL_END_REASONS`, `duration_ms`, `MOVEMENT_LOSS`, `health_flags` bit 0)
for session summaries, keeps occupancy valid for `2 × heartbeat + 60 s` rather than `sensor_stale_seconds`,
and clears them with `engine.clear_internal(source)` when the bridge or broker is
lost. `ChairClient.set_config()` is kept out of MVP. `health.chair` reports the client status and `chair` in `/api/state` holds
the latest fact, battery and health flags as reported, `imu_available`, `episode_open`, and fact counters.
The status is `disabled`, `misconfigured`, `starting`, `connecting`, `connected`,
`bridge_offline`, `unreachable` or `error`; `unreachable` means the client has been
`connecting` for 30 s (`CONNECT_TIMEOUT_S`, as of the last runtime tick). `chair` also
carries `error` (the client's or adapter's error text, or null), `hint` (a fixed
configuration hint, or null, for example when `CHAIR_MQTT_PLAINTEXT` disagrees with
port 1883 or 8883; it never contains credentials) and `connecting_since` (epoch
seconds when the current connecting period began, or null). `chair-mqtt` 1.2.0 does
not report a failed TLS connect, so a TLS mismatch shows as `unreachable` plus the hint
rather than as a specific error. The former
`focusguard/nodeA/user` topic is removed and rejected.

Missing readings stay `null`, never 0. Raw video and speech are never accepted, persisted, forwarded to Influx, or included in the AI request.

The backend publishes (only when `MQTT_ENABLED=true`, and the Mosquitto ACL allows only the `backend` user):

- `focusguard/system/event` QoS 1, not retained, containing newly recorded local
  events, including warnings and session changes. Recent events retained in SQLite
  during broker interruption are delivered on reconnect; this is a bounded recent
  event bridge rather than an unbounded durable MQTT outbox.

The buzzer is not driven over MQTT. In hardware mode the backend beeps it in-process (two 0.12 s beeps) for warning events flagged `beep`.

SQLite records every local sampled point. Optional InfluxDB v2 writes use
`POST /api/v2/write`, measurement `desk_conditions`, tags `mode=demo|hardware`
and `score_version`, and numeric fields `score,score_coverage_percent,occupancy_input,
noise_dbfs,gyro_x,gyro_y,gyro_z,accel_x,accel_y,accel_z,accel_dyn_g,temperature_c,humidity_percent,
fps,vision_confidence,session_seconds`,
string fields `posture,vision_source`, and boolean fields `occupied,good_posture,
person_detected,vision_available,buzzer,session_active` with millisecond
precision. Null measurements are omitted rather than written as false or zero.
Every sampled point reaches the Influx writer exactly once, including points sampled
by the steps inside session controls, mode, scenario and vision source/input changes.
New local events also write measurement `desk_events`, tags `mode,event_type,
severity` and string fields `message,session_id,vision_source` (session ID when available).
Event strings and tags are escaped; an SQLite row cursor forwards each newly
recorded event once per running process. MQTT's physical event bridge forwards
hardware events only, so changing from demo never replays simulator warnings to
the physical network. Writes run
in a separate worker, retry during outages and buffer up to 5000 points. Overflow
is visible as `health.influx_dropped`; originals remain in SQLite. The retry queue
is in memory and is not replayed into Influx after process restart. SQLite remains
the durable history for every sensor point and event during adapter failure.
Influx is not migrated: points written before the rename keep `vision_source="gateway"`,
so queries spanning both periods should treat `gateway` as `hardware_camera`.

The session-summary route always supports a clearly labeled local statistical
summary. Session end (manual end, automatic absence timeout, or a mode change)
also schedules a summary in a separate worker so monitoring and actuation continue
without waiting for the model. Pending summaries are drained on normal shutdown;
the dashboard endpoint remains available to regenerate one explicitly.
**Cloud AI is opt-in and sends an allowlist of seven aggregate statistics
only**: session minutes, average score, good-posture percentage, slouch count,
breaks, noisy minutes and average temperature.
No user/session identifier, source samples, event timeline or media enters the
Gemini prompt. The server calls Google Cloud's GenerateContent API using Application
Default Credentials. A timeout, error, or missing configuration returns a labeled
local summary while monitoring continues.

`backend/uv.lock` stores the backend dependency resolution, including the optional vision extra. `uv sync --locked --no-dev` installs runtime dependencies. Use [the Raspberry Pi guide](../docs/HARDWARE.md) for the camera and GPIO environment. Terminal vision INFO logs show lifecycle, actual delegate, calibration, transitions and approximately two-second performance reports. DEBUG adds derived geometry without media.

## Deterministic testing seam

```python
from backend.engine import CHAIR_SOURCE, VISION_SOURCE, FocusGuardEngine
from backend.storage import Store

engine = FocusGuardEngine(Store(":memory:"), mode="hardware", now=1000)
engine.step(1001, {
    CHAIR_SOURCE: {"occupied": 1},  # internal source; not accepted by ingest()
    VISION_SOURCE: {
        "person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18
    }
})
assert engine.state(1001)["session"]["state"] == "ACTIVE"
```

Every engine operation accepts injected UTC epoch seconds. The engine uses no
wall clock, GPIO or network; the buzzer sink and hardware runtime sit outside it. `step` rejects clock regressions. API tests can use
`create_app(db_path=":memory:", mode="hardware", background=False)` and FastAPI's
TestClient; the runtime is at `app.state.runtime` after entering its lifespan.

## ParentSense demo assignments

`tests/fixtures/assignments_demo.json` is a JSON list of `Assignment` objects (the shared contract
model) for the demo desk `desk001`; `backend.parentsense.store.load_fixture(store, path)` validates
every item, then inserts only the ones whose id is not stored yet and returns how many it inserted. An
invalid item raises `ValueError` naming `item <index>`, and nothing is stored. A stored item is never
touched, so reloading (every restart) keeps its state, redo count, seen time and times. The file holds
fixed times on 2026-12-01 (`+07:00`): a 30-minute study block "Read chapter 3" (16:00-17:00) and the
homework "Math worksheet 4.2" (17:30-19:30, 45 minutes, hand-in by `photo` or `mark_done`). The runtime
passes `today=` (its date in Asia/Bangkok, the household default), and `load_fixture` then moves each new
item by whole days so its `start_after` falls on that date, with the same times of day. The demo
therefore works on any day, but an item stored on an earlier day keeps that day's times.

## ParentSense API (off by default)

Set `PARENTSENSE_ENABLED=true` to mount the assignment API and the window lock. With it off the routes,
the lock and the `ps_*` SQLite tables do not exist, and the engine routes behave as before.

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/api/assignments` | `AssignmentView[]`: the assignment plus `ledger` totals and, while ACTIVE/PAUSED, `current`. `description` (`string \| null`, at most 500 characters) is what the guardian wrote about the finished work. It is `null` until the desk has fetched it from the cloud (`GET /v1/devices/{thingId}/assignments/{id}/brief`, cached in `ps_kv` as `assignment_brief:<id>`, retried with backoff while offline) or when there is none. It is not in the assignments Shadow |
| POST | `/api/assignments/{id}/seen` `/start` `/pause` `/resume` `/finish` | The updated `AssignmentView`. 404 unknown id; 409 not allowed from the current state (a second start, `finish` on homework, another assignment running) |
| GET | `/api/assignments/{id}/ledger` | `LedgerView`: totals, runs, provisional seconds |
| GET | `/api/family-rules`, `/api/guardian-view` | Applied family rules and the desk's sharing policy |
| GET | `/api/pairing` | With the cloud bridge enabled and a PIN set, an unpaired desk returns an eight-character code (`XXXX-XXXX`) valid for 10 minutes. Repeat calls reuse it. Send `X-ParentSense-New-Code: true` to rotate it. The settings Shadow receives the SHA-256 hash of the normalized 8-character code (uppercase, no hyphen) and its expiry. After the Shadow applies both IDs, the response returns `paired: true` and no code. |
| POST | `/api/admin/pin` | `{ "pin": "123456" }`; 204, or 409 when a PIN is already set; 423 during an assignment (no violation) |
| POST | `/api/admin/unlock` | 200 sets the `ps_admin` cookie (HttpOnly, SameSite=Strict, Path=/api, 10 minutes, no `Secure`: the Pi serves plain http on the LAN). 401 wrong PIN; 409 `No PIN set` (not a wrong try, not rate limited); 429 after 5 wrong PINs in 10 minutes; 423 during an assignment (no violation). Outcomes are logged at info, never the PIN |

Errors are `{ "detail": "..." }`. **Window lock:** from ACTIVE through PAUSED and HANDIN_PENDING,
`POST /api/mode`, `/api/vision/input`, `/api/vision/start`, `/api/vision/stop`,
`/api/vision/view`, `/api/vision/preview`, `/api/demo`, `/api/demo/vision-source` and
`PATCH /api/settings` with any key outside the comfort list return 423 `Locked during an assignment`, and the
refusal counts as a `lock_violation` second in the ledger. `POST /api/vision/calibrate` is not locked: calibrating is not a settings change. A comfort-only settings patch passes. Cleanup is
never punished: `POST /api/vision/preview {"enabled": false}` and `POST /api/mode` to the mode already in use
pass, and `GET /api/vision/preview.mjpeg` is refused with 423 without a violation. Starting an assignment
(or resuming one after a restart) turns the camera preview off. Outside a development build the runtime also
keeps a running assignment on hardware data: if the desk is in demo mode (for example after a restart) it
switches to hardware on the next tick and retries a failed switch every 5 seconds. Outside an
assignment, once a PIN is set, a non-comfort `PATCH /api/settings` needs the admin cookie (401 without it).
The desk's own `ParentSenseRuntime` ticks the ledger once per new wall-clock second; a stall of up to 60 s is
replayed, a larger or backwards clock jump feeds one second and is logged. Ledger seconds are labelled
strictly after the newest second a recovered ledger holds, so a restart with the clock behind the last
checkpoint adds no offline run, flags the attempt as clock-unsynced, and never makes ledger time run
backwards. A clean shutdown checkpoints the running ledger.

The paired response currently has null display names. WP06/WP08 own the later additive `SettingsDesired` change for optional `household_name` and `student_name`.

| Variable | Meaning | Default |
| --- | --- | --- |
| `PARENTSENSE_ENABLED` | Mount the API, the lock and the assignment store | `false` |
| `PARENTSENSE_DEV` | Development build: demo (simulator) mode may run an assignment; otherwise starting one switches the desk to hardware mode | `false` |
| `PARENTSENSE_ASSIGNMENTS_FIXTURE` | JSON file of `Assignment` objects loaded at start, relative to the working directory | unset |
| `PARENTSENSE_ASSUME_CLOCK_SYNCED` | Treat the clock as synced (laptops, tests); otherwise `/run/systemd/timesync/synchronized` (systemd-timesyncd, Raspberry Pi OS) decides, and only where `/run/systemd/timesync` does not exist, `timedatectl` (answers cached 30 s) | `false` |
| `PARENTSENSE_CLOUD_ENABLED` | Start the MQTT/TLS bridge and outbox when ParentSense is enabled | `false` |
| `PARENTSENSE_THING_NAME` | IoT Thing name | unset |
| `PARENTSENSE_IOT_ENDPOINT` | AWS IoT data endpoint hostname for MQTT over TLS on port 8883 | unset |
| `PARENTSENSE_CERT_DIR` | Directory containing `certificate.pem.crt`, `private.pem.key` and `AmazonRootCA1.pem` | `/etc/parentsense` |

Official API references used for implementation:
[FastAPI lifespan](https://fastapi.tiangolo.com/advanced/events/),
[Eclipse Paho Python](https://eclipse.dev/paho/clients/python/docs/),
[InfluxDB v2 HTTP writes](https://docs.influxdata.com/influxdb/v2/write-data/developer-tools/api/),
[Gemini authentication](https://docs.cloud.google.com/gemini-enterprise-agent-platform/machine-learning/authentication).
