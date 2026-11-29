# pi_hub → FocusGuard integration — design

Date: 2026-11-28 · Status: draft for approval · Owner: project lead (user)

## 1. Intent

A teammate built `pi_hub/pi_sensor_hub.py` as a standalone Pi script that
duplicates FocusGuard's Raspberry Pi gateway, against hardware FocusGuard
never had right. FocusGuard's gateway, in turn, was written for components
that do not exist (BME280, BH1750, lamp, fan, ESP32 Node B, PIR).

The goal is one Pi-side program: the FocusGuard backend running on the Pi as
the **edge backend**, loading a **hardware layer** in which every sensor,
actuator and the camera sits behind a class interface, so the backend daemon
never talks to GPIO/I2S/PWM directly. A separate **cloud backend** (ParentSense)
comes later and is out of scope here.

The work is split across sessions:

| Phase | Where | Session | What |
|---|---|---|---|
| **P1 — hardware bench** | `pi_hub/` | **this session** | Write the new hardware layer and MediaPipe-based camera tracking in their final, migratable form, plus a bench CLI that proves the real hardware works and measures frame rate |
| **P2 — targeted migration** | `fg-chair-fix/` | a later session | Move the P1 hardware layer into FocusGuard, remove non-existent hardware, apply the targeted engine refactor (§6) |
| **P3 — full engine split** | `fg-chair-fix/` | future, unscheduled | Break `FocusGuardEngine` into separate components (§7) |

This session only **plans** P2 and P3; it implements P1.

## 2. Real hardware (source of truth)

Raspberry Pi 5, Raspberry Pi OS Bookworm 64-bit, Python 3.11.

| Device | Interface | Pin / bus | Notes |
|---|---|---|---|
| DHT11 temp/humidity | single-wire GPIO | BCM4 (pin 7) | flaky reads (checksum/timing); ≥ 2 s between reads |
| I2S microphone | ALSA via `sounddevice` | I2S | reported in **dBFS**, uncalibrated; stereo, use the stronger channel |
| Pi CSI camera | Picamera2 (apt package) | CSI | also supplies an estimated `Lux` per frame from frame metadata |
| Pan servo | kernel hardware PWM | BCM13 (pin 33), PWM channel 1 | needs `dtoverlay=pwm,pin=13,func=4`; **continuous-rotation** servo (no position feedback) |
| Buzzer | gpiozero `PWMOutputDevice` | BCM24 (pin 18) | passive buzzer driven at 2500 Hz |

Does **not** exist anywhere: ESP32 Node B, PIR, BME280, BH1750, lamp, fan,
Node A (FSR/VL53L0X). The Smart Chair (`chair/`) does exist and reaches
FocusGuard only through `ChairClient`. Stale docs are listed in
`../STALE_DOCS.md` (workspace root).

## 3. Decisions already made

- **One program.** The edge backend loads the hardware layer in-process. No
  MQTT between drivers and the backend. MQTT stays for the chair
  (`ChairClient`) and outbound events (later the cloud).
- **MediaPipe only.** Pan tracking uses the pose landmarks that posture
  classification already needs: one model per frame. YOLO and the NCNN model
  are dropped.
- **Posture is `UNKNOWN` while the camera moves** (servo pulse active or settling).
- **Actuators are only buzzer and pan servo**, in every repo.
- **Laptop testing stays possible:** every interface has a laptop stand-in
  (OpenCV webcam, logging servo/buzzer, unavailable sensors).
- **Noise in dBFS**, no calibration offset.
- **Light:** estimated from Picamera2 `Lux` metadata, **displayed only**, labelled
  as an estimate. A future "too dark" rule may use it once calibrated. On a
  laptop webcam light is unavailable.
- **Presence:** fresh chair occupancy wins; otherwise a confident camera person
  detection decides. No PIR.
- **Engine refactor for P2 is targeted (B)**; the full split (C) is future.

## 4. Goals, non-goals, anti-goals

**Goals (P1)**
- Each real device can be checked individually on the Pi with a clear PASS/FAIL.
- Live tracking keeps a seated person near the frame centre.
- Measured numbers for the real Pi: FPS and inference time with tracking only,
  and with tracking + FocusGuard posture classification; ambient dBFS baseline;
  DHT11 read success rate.
- The hardware layer and tracker are written so P2 can copy them into
  FocusGuard with import-path changes only.
- Tracker, subject selection, dBFS maths and sensor freshness are unit-tested
  on the laptop without hardware.

**Non-goals**
- Any FocusGuard change in this session (P2/P3 are plans only).
- A search sweep when the person leaves the frame (camera stops and waits).
- Absolute camera angle / homing (servo has no feedback).
- Calibrating the mic to dB SPL or the lux estimate to a light meter.
- The cloud tier.

**Anti-goals** (failure even if it "works")
- The servo pulse blocking the frame loop (pi_hub's `time.sleep` inside the
  vision loop) — this is exactly the frame-drop worry.
- Posture labels produced from frames taken while the camera was moving.
- Camera frames or landmarks leaving the process: no files, no network. Preview
  is local-display only; CSV holds numbers only. **Single exception:** the
  bench-only debug stream (§5.7a), which never migrates.
- Bench code that diverges from what P2 migrates (a second throwaway design).
- Reporting a missing/failed reading as 0, or stating hardware performance that
  was not measured.

## 5. P1 — the pi_hub hardware bench (this session)

### 5.1 Layout

```
pi_hub/
  pyproject.toml          uv project, Python 3.11, Pi-only deps behind linux/aarch64 markers
  hardware/               ← migrates to fg-chair-fix/backend/hardware/ in P2
    interfaces.py         Reading, Frame, Sensor, Buzzer, PanServo, FrameSource protocols
    worker.py             SensorWorker: background thread, last good reading + age + error count
    sensors/dht11.py      DHT11Sensor
    sensors/mic.py        I2SMicSensor (device auto-select, dBFS)
    actuators/buzzer.py   PWMBuzzer (non-blocking bounded beep patterns)
    actuators/servo.py    HardwarePWMServo (sysfs PWM, non-blocking timed pulses)
    camera/picamera.py    PiCameraSource (frame + Lux metadata)
    camera/opencv.py      OpenCVCameraSource (laptop webcam)
    fakes.py              LoggingServo, LoggingBuzzer, UnavailableSensor, ScriptedFrameSource
    factory.py            build_hardware(profile="pi"|"laptop") from env
  vision/                 ← tracker + subject migrate in P2; pose wrapper is replaced by backend's
    pose.py               thin MediaPipe PoseLandmarker wrapper (VIDEO mode, num_poses=2)
    subject.py            subject choice + horizontal centre from landmarks
    tracker.py            PanTracker state machine (pure logic, injected clock)
  bench/
    __main__.py           `python -m bench check|run|sensors`
    stream.py             debug MJPEG server (bench only, never migrated, §5.7a)
  tests/                  unittest, runs on the laptop
  pi_sensor_hub.py        old script, kept until the bench passes on the Pi, then deleted
```

`hardware/` and `vision/tracker.py`/`vision/subject.py` import nothing from
`bench/` or from FocusGuard, so they move as-is.

### 5.2 Interfaces

```python
@dataclass(frozen=True)
class Reading:
    values: dict[str, float | None]   # e.g. {"temperature_c": 24.0, "humidity_percent": 55.0}
    captured_at: float                 # time.monotonic() of the successful read
    ok: bool
    error: str | None = None

class Sensor(Protocol):
    name: str
    min_interval_s: float
    def read(self) -> Reading: ...      # may block; called only from its SensorWorker thread
    def close(self) -> None: ...

class SensorWorker:                     # one thread per sensor
    def latest(self) -> Reading | None  # last good reading; caller judges staleness from captured_at
    def health(self) -> dict            # ok, consecutive_failures, last_error, age_s

@dataclass(frozen=True)
class Frame:
    image: np.ndarray                   # RGB, never leaves the process
    captured_at: float
    lux_estimate: float | None          # Picamera2 metadata "Lux"; None on OpenCV

class FrameSource(Protocol):
    def read(self) -> Frame | None: ...
    def close(self) -> None: ...

class PanServo(Protocol):
    def pulse(self, speed: float, seconds: float) -> None: ...  # non-blocking; returns immediately
    def brake(self) -> None: ...        # drive neutral (active stop)
    def release(self) -> None: ...      # PWM off
    @property
    def busy_until(self) -> float: ... # monotonic time the current pulse ends

class Buzzer(Protocol):
    def beep(self, count: int = 1, on_s: float = 0.15, off_s: float = 0.10) -> None: ...  # non-blocking, bounded
    def off(self) -> None: ...
```

Missing data is `None`, never 0. Every driver's `close()` leaves outputs off.

### 5.3 Sensors

- **DHT11:** `adafruit_dht.DHT11(board.D4, use_pulseio=False)`; up to 3 tries
  per read with 0.25 s gaps (from pi_hub); `min_interval_s = 2.0`. A failed read
  keeps the previous good reading in the worker, so it shows as aging, not wrong.
- **I2S mic:** choose the first input device whose name contains `i2s`,
  `snd_rpi`, `adau` or `googlevoicehat` (from pi_hub), overridable by env
  `MIC_DEVICE`. Record 1.0 s at 48 kHz stereo float32, remove DC per channel,
  take the larger channel RMS, `dbfs = 20·log10(rms + 1e-9)`. Values:
  `noise_dbfs`, `noise_rms`.

### 5.4 Camera and light

- **PiCameraSource:** Picamera2 video config, 640×480 RGB888 by default (env
  `CAMERA_WIDTH`/`CAMERA_HEIGHT`). Each read uses `capture_request()`, takes
  the array and `get_metadata().get("Lux")`, then releases the request.
- The lux estimate is reported only when the camera is not moving (§5.5);
  otherwise `None`.
- **OpenCVCameraSource:** `cv2.VideoCapture(index)`, BGR→RGB, `lux_estimate=None`.

### 5.5 Tracking

**Subject centre** (`subject.py`): from each detected pose, use the mean x of
the visible shoulders (11, 12) and hips (23, 24) with visibility ≥ 0.5; if none
are visible, use the nose (0). With two poses, choose the one whose landmark
bounding box is largest, as pi_hub did with person boxes. Output: normalised
error `(cx − 0.5) / 0.5` in −1…1, or `None`.

**PanTracker** (`tracker.py`) is pure logic with an injected clock:
`update(error: float | None, now: float) -> TrackerOutput`. The output holds
`state`, an optional `pulse(speed, seconds)`, `brake`, `release`, and
`camera_moving: bool`.

| State | Meaning | Transitions |
|---|---|---|
| `IDLE` | no subject; servo released | subject seen → `CENTERED` or `TRACKING` |
| `TRACKING` | outside the start deadzone; issue one pulse | after the pulse → `SETTLING` |
| `SETTLING` | pulse running or settle time not over; ignore errors | settle time over **and one frame captured after it** → re-evaluate |
| `CENTERED` | inside the stop deadzone; brake for `STOP_HOLD`, then release | error ≥ start deadzone → `TRACKING`; subject lost → `LOST` |
| `LOST` | subject missing; held for `LOST_HOLD_S` using the last smoothed error | reappears → re-evaluate; timeout → brake, release, `IDLE` |

Tuning carried over from pi_hub as defaults (env-overridable): stop deadzone
0.10, start deadzone 0.15, pulse 45–85 ms scaled by error, settle 0.12 s,
stop hold 0.50 s, lost hold 0.30 s, breakaway speed ±0.08, neutral trim 0.0,
`INVERT_DIRECTION`, smoothing 0.65 new / 0.35 old (reset after a loss).

`camera_moving` is true from pulse start until settle ends. The run loop uses
it to (a) set posture `UNKNOWN` and (b) drop the lux estimate.

**Non-blocking pulses:** `HardwarePWMServo.pulse` writes the duty cycle and
schedules the brake on a timer thread, so the frame loop keeps capturing and
inferring during the pulse. This fixes pi_hub's blocking `time.sleep`.

**Laptop servo stand-in:** logs every command and keeps an *estimated* angle
(speed × time) for debugging only; it is labelled as an estimate.

### 5.6 Posture in the bench (cost measurement)

`bench run --posture` imports FocusGuard's `PostureClassifier` and
`subject_ambiguous` from a FocusGuard checkout (env `FOCUSGUARD_DIR`, default
`../fg-chair-fix`), as `raspberry_pi/vision.py` does today, and feeds it the
same landmarks. This measures the real combined cost of tracking + posture.
Without `--posture`, only tracking runs. The bench does not copy posture code.
`--view side|front` picks the classifier view (default `side`, the FocusGuard Pi
default); calibration is stored in `pi_hub/calibration.json` and redone with
`--calibrate`.

Sysfs PWM export/write needs a user in the `gpio` group (Pi OS udev rule) or
root; `bench check` reports a permission error explicitly rather than as
"servo missing".

### 5.7 Bench CLI

- `python -m bench check` — opens each device once and prints a table:
  - DHT11: one good read within 3 tries
  - mic: device found, finite dBFS
  - camera: frames arrive, and whether Lux metadata is present
  - servo: PWM chip found and exported; a short ±pulse runs on `--move` only
  - buzzer: one beep
  
  Exit code is non-zero if any device fails. Devices can be skipped with flags.
- `python -m bench sensors [--seconds N]` — runs the DHT11 and mic workers and
  prints readings, success rate and dBFS min/median/max, to choose noise
  thresholds from the real room baseline.
- `python -m bench run [--profile pi|laptop] [--posture] [--preview] [--csv PATH] [--no-servo]`
  — live loop: frame → pose → subject → tracker → servo, plus sensor workers.
  It prints a status line about once per second: state, error, FPS,
  inference ms, posture, lux estimate, temp/humidity, dBFS.
  - `--preview`: draws landmarks and state in a local OpenCV window only.
  - `--csv`: numeric metrics only (no imagery, no landmarks).
  - The startup beep and the "person centred" beep are opt-in.

### 5.7a Debug video stream (bench only — never migrated)

The Pi runs headless, so `bench run --stream [PORT]` (default 8765) serves the
annotated feed over HTTP so it can be viewed through an SSH tunnel:
`ssh -L 8765:127.0.0.1:8765 pi@<host>`, then open `http://localhost:8765/`.

- Lives only in `bench/stream.py`. Nothing in `hardware/` or `vision/` imports
  it, P2 does not copy it, and the FocusGuard design keeps its "no frames over
  the network" rule.
- Python stdlib `ThreadingHTTPServer`, **bound to 127.0.0.1 only** (the SSH
  tunnel is the only way in); off unless `--stream` is given; no auth beyond that.
- `/` — a minimal HTML page with the `<img>` plus a text status line;
  `/stream.mjpg` — `multipart/x-mixed-replace` MJPEG; `/status.json` —
  the current numeric status line.
- Frames are the same overlay as `--preview` (landmarks, subject centre,
  deadzone lines, tracker state, FPS, `camera_moving`).
- JPEG encoding runs on the HTTP thread from the latest annotated frame (no
  queue, newer frames replace older), capped at 10 fps (`--stream-fps`) and
  quality 70, so a slow viewer never stalls the vision loop.
- Encoding still uses Pi CPU: FPS measured with `--stream` on is marked as such
  and is not the headline number in `BENCH_RESULTS.md`.
- No recording; nothing is written to disk.

### 5.8 Testing

- **Unit tests (laptop, `uv run python -m unittest discover -s tests -v`):**
  - tracker transitions, deadzone hysteresis, pulse scaling, settle-then-fresh-frame
    rule, lost hold, `camera_moving` windows, invert direction
  - subject centre and choice
  - dBFS maths (silence, a known sine, stereo channel choice)
  - DHT retry and last-good behaviour with a fake device
  - SensorWorker staleness and failure counts
  - factory profiles
  - servo duty-cycle maths against a temp-dir fake sysfs
  - stream server: binds only to 127.0.0.1, serves a multipart response, and a
    stalled client does not block frame publishing
- **Laptop integration:** `bench run --profile laptop --preview` with the
  webcam and logging servo.
- **On the Pi (user runs):** `bench check`, `bench sensors --seconds 60`,
  `bench run`, and `bench run --posture --csv`. The measured numbers are
  recorded in `pi_hub/docs/BENCH_RESULTS.md` by whoever runs them. No numbers
  are written there before they are measured.

### 5.9 Dependencies

- uv project, `requires-python = "==3.11.*"`.
- Common: `numpy`, `opencv-python`, `mediapipe==0.10.18` (pinned by FocusGuard
  for the aarch64 wheel).
- Linux/aarch64 only: `adafruit-circuitpython-dht`, `Adafruit-Blinka`,
  `gpiozero`, `lgpio`, `sounddevice`.
- `picamera2` comes from apt, so on the Pi the venv uses system site packages
  (as FocusGuard's `docs/HARDWARE.md` does).
- The MediaPipe `pose_landmarker_lite.task` model is downloaded once to
  `pi_hub/models/`.

## 6. P2 — targeted migration into FocusGuard (later session, plan only)

### 6.0 Status refresh (2026-11-28, against FocusGuard `master` b8335f3)

PR #1 (`fix/chair-node-a-misunderstanding`) has merged. It already did most of
§6.2 and §6.3: the lamp, fan, Node B/PIR, BME280/BH1750, `esp32/`,
`raspberry_pi/`, `/api/actuators` and distance sensing are gone, and noise is
`noise_dbfs` with `noise_warning_dbfs` (−20, provisional) and a constant
`QUIET_DBFS = −50` (score `VERSION` 2). The refreshed plan is
`docs/superpowers/plans/2026-11-28-p2-pi-hub-migration.md`. Changes from the
text below:

- What remains of §6.2 is the MQTT desk interface: the `focusguard/gateway/environment`
  and `/vision` topics, `POST /api/telemetry`, `focusguard/actuator`,
  `actuator_state`, `focusguard/config`, the Mosquitto `gateway` user and
  `evaluation/latency_capture.py`. All desk inputs become in-process sources.
- `DISTANCE_WARNING` and `too_close_events` no longer exist; the rule table has four rules.
- `quiet_dbfs` becomes a setting with today's default −50 (not −45), so scores
  do not change and `VERSION` stays 2.
- **Added by the user:** strict typing as a first-class part of the backend, in
  the style of `chair/chair_mqtt` (pyright 1.1.414 strict, frozen strict
  pydantic models, no implicit `Any`). It ratchets module by module through P2
  and covers all of `backend/` when P2 ends. Tests are excluded, as in `chair/`.
- The Pi runs Trixie with Python 3.13 (see the P2 plan header), so the aarch64
  pins move to `mediapipe==1.2.3`, `numpy>=2.2`, `opencv-contrib-python>=4.12,<5`.

Branch `fix/chair-node-a-misunderstanding` in `fg-chair-fix/`, or a branch
from it.

### 6.1 Hardware layer in the backend
- Copy `pi_hub/hardware/` → `backend/hardware/` and `pi_hub/vision/{tracker,subject}.py`
  → `backend/vision/`.
- Replace `backend/vision/service.py`'s `_OpenCVCamera`/`_PiCamera` with
  `FrameSource`. `LocalVisionService` already takes an injectable
  `camera_factory`.
- Add a per-frame hook that passes landmarks to `PanTracker` and gates posture
  with `camera_moving`.
- Choose the hardware profile from `backend/.env` (`HARDWARE_PROFILE=pi|laptop`).
  The browser PC camera mode stays as is.
- Feed sensor readings into the engine in-process as internal sources (like
  `CHAIR_SOURCE`), not MQTT topics: `pi_environment` (`temperature_c`,
  `humidity_percent`), `pi_audio` (`noise_dbfs`), and vision gains
  `lux_estimate`, `camera_moving`, `tracker_state`.
- Delete the `raspberry_pi/` gateway (`gateway.py`, `sensors.py`,
  `actuators.py`, `mqtt_client.py`, `vision.py`) after its useful parts are
  covered. Check `evaluation/` scripts that load `raspberry_pi/.env`.

### 6.2 Removals
- **Lamp/fan:** `actuators` dict fields, `set_actuators`, `/api/actuators`,
  `_actuate` lamp/fan logic, settings `light_target_lux` and
  `temperature_fan_c`, and the frontend Settings/Devices/DeskIllustration/DemoLab
  parts.
- **Node B/PIR:** `NODE_B_TOPIC`, `motion`, `noise_db`, `noise_level`, the
  `noise_threshold` setting, PIR in `_fuse_presence`, the Node B device card,
  `esp32/`, and the Mosquitto `nodeB` user/ACL.
- **BME280/BH1750:** `pressure_hpa` and sensor `lux` (replaced by
  `lux_estimate`), `focusguard/gateway/environment` and `/vision` topics, and
  `focusguard/actuator` and `actuator_state` topics.
- **Saved settings:** stored settings that hold removed keys must be filtered
  on load. Today `self.settings.update(saved)` would bring them back.
- **Everywhere a field is listed:** simulator scenarios (`_simulate`, remove
  `dark` or make it show the estimate only), sample point, session averages
  (`lux_integral` → `lux_estimate`), Influx line, CSV export, Grafana
  dashboard, frontend types/fixtures, `API.md`. Then work through `STALE_DOCS.md`.

### 6.3 Noise in dBFS
- New setting `noise_warning_dbfs` (range −90…0) replaces `noise_warning_db`.
- New `quiet_dbfs` replaces `QUIET_DB` in `study_score.py`. The 30 dB falloff
  keeps its meaning, because a dB difference is the same in dBFS. The noise
  component becomes `100·max(0, 1 − max(0, dbfs − quiet_dbfs)/30)`.
- Defaults come from the P1 `bench sensors` baseline. Until then, use
  pi_hub's −20 dBFS warning and a placeholder quiet level, marked unmeasured.
- Bump the score `VERSION`.

### 6.4 Targeted engine refactor
1. **`EventType` enum** (`str` enum, so stored values stay the same) listing
   every event type now emitted as a string (≈18 call sites).
2. **Rule table.** Replace the inline `_warn` calls in `step()` with
   ```python
   @dataclass(frozen=True)
   class WarningRule:
       key: EventType
       condition: Callable[[RuleContext], bool]   # context = sensors, session, settings, present
       duration_setting: str | None                # None → fires immediately (break reminders)
       message: str | Callable[[RuleContext], str]
       beeps: bool = True
       session_counter: str | None = None          # e.g. "slouch_events"
       requires_session: bool = False
   ```
   `_warn` stays as the debounce/cooldown/rule-status engine. Its name-based
   counter special cases move into `session_counter`. The adaptive break
   interval moves into the rule's condition.
3. **Event sinks.**
   ```python
   class EventSink(Protocol):
       def handle(self, event: dict) -> None: ...   # must not block; called after store.save_event
   ```
   `FocusGuardEngine(..., sinks=[...])`. The sinks are:
   - **StoreSink:** today's behaviour.
   - **MqttEventSink:** publishes `focusguard/system/event` as events happen,
     replacing the 200-event polling and `seen_events` in
     `MqttBridge.publish`. Later the cloud forwarder hooks in here.
   - **BuzzerSink:** beeps when an event comes from a rule with
     `beeps=True`, `buzzer_enabled` is on, and presence and the session are
     active.
   
   The `buzzer_until` / `actuators["buzzer"]` coupling in `_warn` and
   `_actuate` goes away. The sample point keeps a `buzzer` flag for
   "beeped in the last second".
4. Presence fusion, session state and scoring logic stay where they are (P3).

### 6.5 Verification for P2
- `make`/`uv` test suites of FocusGuard pass. Engine tests are updated for the
  removed fields, and new tests cover the rule table, sinks, settings filtering
  and the dBFS score.
- The frontend typechecks, lints and passes its tests.
- On the Pi, the backend in hardware mode shows DHT11, mic, camera/tracker and
  buzzer as live sources. The P1 bench numbers are referenced, not restated.

## 7. P3 — full engine split (done)

After P2 merges and before the cloud tier needs a stable event stream, split
`FocusGuardEngine` (≈770 lines) into:

- `SourceRegistry`: input schemas, validation, freshness, building the sensor snapshot
- `PresenceFusion`: chair over camera, held detection
- `SessionTracker`: start/pause/break/end, accounting, persistence
- `RuleEngine`: the P2 rule table plus debounce/cooldown
- `Scorer`: `study_score`
- `OutputBus`: the P2 sinks plus the sample/Influx writer

`FocusGuardEngine.step()` would only run these in order. Do the split one piece
at a time, each with its own tests, keeping the public `state()` and API
responses unchanged.

### 7.1 Outcome (2026-11-29, branch `refactor/engine-p3`)

Done, as planned in `docs/superpowers/plans/2026-11-29-p3-engine-split.md`.
`FocusGuardEngine` is a façade that owns the lock, mode, vision source and
simulator. The components are `SourceRegistry` (`backend/core/sources.py`),
`fuse_presence` plus `PresenceTracker` (`backend/core/presence.py`, the
`PresenceFusion` box), `SessionTracker` (`backend/core/session.py`), `RuleEngine`
(`backend/rules.py`), the `study_score` function as the Scorer, and `OutputBus`
(`backend/core/outputs.py`, with Influx as a sample listener). A golden
characterization test (`tests/test_engine_golden.py`) pinned the behaviour
through the split. `docs/ARCHITECTURE.md` lists the `step()` order.

The user lifted the "keep `state()` and the API unchanged" rule on 2026-11-29.
The only API changes are these four:

1. `vision_source` `gateway` → `hardware_camera` (a one-time SQLite migration
   renames stored rows; Influx points keep `gateway`).
2. Session `end_reason` `gateway_restart` → `backend_restart`.
3. The chair snapshot gains `error`, `hint` and `connecting_since`.
4. The chair status gains `unreachable` (30 s of connecting).

Known follow-ups, not done in P3:

- `chair-mqtt` 1.2.0 does not report a failed TLS connect, so the Devices card
  can show only `unreachable` and a configuration hint. A release that exposes
  the connect failure belongs in the `chair/` repository.
- A saved calibration whose `upperBody` lacks `faceReference` raises `KeyError`
  instead of `ValueError` (`backend/vision/posture.py` `load_calibration`). The
  split preserved this behaviour.

## 8. Calls made by Claude (check these)

1. The servo is **continuous-rotation**, inferred from pi_hub's neutral-trim and
   breakaway-speed logic; so there is no angle control, homing or search sweep.
2. The buzzer is **passive at 2500 Hz via PWM** (pi_hub), not FocusGuard's
   active on/off `Buzzer`.
3. The camera is 640×480 by default (pi_hub used 320×240 for YOLO; MediaPipe
   lite is fine with 640×480, and the env can lower it if FPS is short).
4. Subject choice uses the largest pose, as pi_hub did. FocusGuard's
   `subject_ambiguous` still gates posture.
5. The bench imports FocusGuard posture code rather than copying it.
6. The light field is renamed `lux` → `lux_estimate`, so nobody mistakes it for a
   light-meter reading.
7. These docs live in `pi_hub/docs/` (pi_hub is not a git repo). The P2 session
   copies this spec into `fg-chair-fix/docs/` when it starts.
8. No search sweep when the person leaves; the tracker brakes, releases and waits.
9. Posture calibration is taken while the tracker is `CENTERED`. Whether it
   stays valid as the camera pans across a session is a bench question, not an
   assumption.
