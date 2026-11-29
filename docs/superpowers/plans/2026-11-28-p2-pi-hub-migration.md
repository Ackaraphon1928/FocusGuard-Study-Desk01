# P2: pi_hub migration, targeted engine refactor and strict typing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the FocusGuard backend the single Pi edge program. It loads the pi_hub hardware layer in-process, drives the pan tracker from its own camera loop, and replaces the desk MQTT interface with in-process sources. It also gets the targeted engine refactor (`EventType` enum, `WarningRule` table, event sinks including the buzzer) and becomes strictly typed throughout `backend/`.

**Architecture:**
- `backend/hardware/` is a copy of `pi_hub/hardware/`. `backend/hardware_runtime.py` owns it.
- The DHT11 and mic `SensorWorker`s feed `engine.ingest_internal` once per tick.
- `LocalVisionService` reads a `FrameSource`, runs `PanTracker` → `PanServo`, and reports posture as `UNKNOWN` while the camera moves.
- Warnings come from a `WARNING_RULES` table. Events fan out to `EventSink`s (MQTT, buzzer).
- Presence, session and score logic stay inside `FocusGuardEngine`; splitting them out is P3.

**Tech Stack:** Python ≥3.11 (3.13 on the Pi), FastAPI, pydantic 2, uv, unittest, pyright 1.1.414 strict; React/TypeScript (Vite, Vitest).

**Spec:** `docs/superpowers/specs/2026-11-28-pi-hub-focusguard-integration-design.md`, §2, §3, §6 (read §6.0 first, then the original §6 text). The pi_hub source is at `../pi_hub/` (not a git repo). Its `README.md` and tests describe the hardware layer.

## Global Constraints

- **Where to work:** worktree `../fg-pi-hub-p2` on branch `feat/pi-hub-p2`, created from `master` (b8335f3). Run every command from the worktree root. Leave `../fg-chair-fix` alone.
- **Backend tests:** `uv run --project backend --locked python -m unittest discover -s tests -v`. The baseline is 360 tests, all OK.
- **Type check:** `uv run --project backend --locked pyright -p backend`. It must report `0 errors` at the end of every task, for the files in that task's pyright `include`.
- **Frontend:** `npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend test`.
- **Typing style (from `chair/chair_mqtt`):**
  - Pyright runs in `strict` mode with `pythonVersion = "3.11"`, and tests are excluded.
  - Pydantic models subclass `StrictModel` (`extra="forbid", strict=True, frozen=True`).
  - Decoded JSON is `JsonObject = dict[str, object]`, narrowed through `backend/_narrow.py` helpers (`known_object`, `known_str`, …) or model validation.
  - No `# type: ignore` and no `# pyright: ignore` without a trailing reason. Explicit `Any` only at third-party boundaries that ship no types (mediapipe, picamera2, adafruit_dht, gpiozero, boto3), each wrapped once behind a typed `Protocol`.
- **Chair:** data arrives only through `ChairClient` (`backend/chair.py`). Never subscribe to `smartchair/v1/...`, and don't reintroduce Node A, ESP32 code or a `raspberry_pi/` gateway.
- **Posture labels are fixed:** `GOOD`, `SLOUCH`, `LEAN_FORWARD`, `LEAN_LEFT_RIGHT`, `NO_PERSON`, `UNKNOWN`. Posture is `UNKNOWN` while `camera_moving`.
- **Frames stay local:** camera frames and landmarks never reach SQLite, Influx, CSV, MQTT, logs or the network. `pi_hub/bench/` is not migrated.
- **New source and field names:**
  - Sources: `vision`, `pi_environment` (`temperature_c` −40..85, `humidity_percent` 0..100), `pi_audio` (`noise_dbfs` −200..0).
  - Vision gains `lux_estimate` (0..100000, labelled "estimate" everywhere) plus the diagnostics `camera_moving` (bool) and `tracker_state` (`IDLE|TRACKING|SETTLING|CENTERED|LOST`).
- **Settings:** add `quiet_dbfs` (default −50.0, range −90..0, must be < `noise_warning_dbfs`). Score `VERSION` stays 2.
- **Event type strings stay byte-identical** to today's.
- **Missing data:** missing data is `None`, never 0. Only hardware numbers measured in `../pi_hub/docs/BENCH_RESULTS.md` may be quoted (it is empty today).
- **Commits:** end every message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **`HARDWARE_PROFILE=pi` on a laptop, or a Pi with one part missing (no PWM permission, no mic).** The backend starts, each failed part shows `unavailable` with its error, and the API and other parts keep working. Test: Task 4, `test_failed_part_is_unavailable_and_others_work`.
2. **Laptop webcam with no real servo.** Pan tracking is off, so posture is never forced to `UNKNOWN` by a fake `camera_moving`. Test: Task 5, `test_laptop_profile_never_gates_posture`.
3. **A sensor that starts failing mid-run (DHT11 checksum streak, mic unplugged).** Its values become `None` after `sensor_stale_seconds`. An old reading is never re-ingested as fresh, and nothing shows 0. Test: Task 4, `test_failing_sensor_ages_out_to_none`.
4. **A sink that raises (MQTT down, buzzer error).** The event is still stored, the other sinks still run, and `step()` completes. Test: Task 7, `test_failing_sink_does_not_break_others`.
5. **No beeps out of context.** A warning while absent, with no active session, in demo mode or with `buzzer_enabled=false` makes no beep. Test: Task 7, `test_buzzer_sink_only_beeps_flagged_hardware_events`.

---

### Task 1: Tooling, Pi pins, and the hardware layer

**Files:**
- Create `backend/hardware/**` as a copy of `../pi_hub/hardware/` (every `.py`).
- Create `backend/vision/tracker.py` as a copy of `../pi_hub/vision/tracker.py`.
- Create `backend/vision/pan_subject.py` as a copy of `../pi_hub/vision/subject.py`. It is renamed because `backend/vision/subject.py` already exists.
- Create `backend/_narrow.py` and `backend/models.py` (only `JsonObject` and `StrictModel` in this task).
- Create `tests/test_hw_*.py`, copied from `../pi_hub/tests/test_{buzzer,camera,dht11,factory,fakes,mic,servo,worker,subject,tracker}.py`. Don't copy `test_cli`, `test_loop`, `test_pose` or `test_stream`.
- Modify `backend/pyproject.toml`, then run `uv lock` to update `backend/uv.lock`.
- Copy `docs/superpowers/specs/…design.md` and this plan into the worktree. They are untracked in the main checkout.

**Interfaces:**
- Produces `backend.hardware.factory.build_hardware(profile: str | None = None, env: Mapping[str, str] = os.environ, *, skip: frozenset[str] = frozenset(), tolerant: bool = False) -> Hardware`.
  - With `tolerant=True`, a part whose constructor raises is replaced by its fallback: `UnavailableSensor`, `LoggingServo`, `LoggingBuzzer` or `ScriptedFrameSource([])`. The error goes in `Hardware.errors: dict[str, str]`.
  - `Hardware` fields are typed `frames: FrameSource`, `servo: PanServo`, `buzzer: Buzzer`, `sensors: dict[str, Sensor]`, `errors: dict[str, str]`.
- Produces `detect_profile`, `PanTracker`, `TrackerConfig`, `TrackerOutput`, `SensorWorker`, `Reading`, `Frame`, and `choose_subject` / `subject_center_x` / `tracking_error`, all unchanged from pi_hub.

- [ ] **Step 1:** Create the worktree and branch, copy the spec and plan in, and commit them: `docs: add pi_hub integration spec and P2 plan`.
- [ ] **Step 2: Update `backend/pyproject.toml`.**
  - Change the aarch64 `vision` pins to `mediapipe==1.2.3`, `numpy>=2.2`, `opencv-contrib-python>=4.12,<5` (marker `sys_platform == 'linux' and platform_machine == 'aarch64'`, no python cap).
  - Set `required-environments` to `python_version == '3.13'`.
  - Add a `hardware` extra: `numpy>=2.2`, `sounddevice`, plus, behind the aarch64 marker, `adafruit-circuitpython-dht`, `Adafruit-Blinka`, `gpiozero`. `lgpio` and `picamera2` come from apt, as noted in the HARDWARE docs in Task 9.
  - Add `pyright==1.1.414` to the `dev` group.
  - Add `[tool.pyright]`: `typeCheckingMode = "strict"`, `pythonVersion = "3.11"`, `include = ["_narrow.py", "models.py", "hardware", "vision/tracker.py", "vision/pan_subject.py"]`, `exclude = ["**/__pycache__", ".venv"]`.
  - Add `backend.hardware`, `backend.hardware.sensors`, `backend.hardware.actuators` and `backend.hardware.camera` to `[tool.setuptools] packages`.
  - Run `uv lock`. Expected: it resolves, with the aarch64/3.13 environment present in `uv.lock`.
- [ ] **Step 3: Copy the files.** Rewrite imports: `hardware.` → `backend.hardware.`, `vision.subject` → `backend.vision.pan_subject`, `vision.tracker` → `backend.vision.tracker`. Add a test `test_tolerant_build_records_errors`: with `tolerant=True` and the servo factory patched to raise `PermissionError("pwm")`, `hw.errors == {"servo": "pwm"}` and `hw.servo` is a `LoggingServo`.
- [ ] **Step 4:** Run the backend tests. Expected: 360 tests plus the copied tests, all OK.
- [ ] **Step 5:** Run pyright. Fix strict errors in the copied code with annotations only (for example `Hardware` field types, `Callable` signatures, a typed `Protocol` for the `picamera2`, `adafruit_dht` and `gpiozero` objects). Expected: `0 errors`. Behaviour must not change, and the copied tests stay green.
- [ ] **Step 6:** Commit: `feat: import the pi_hub hardware layer and pan tracker, add strict pyright`.

### Task 2: In-process desk sources (remove the desk MQTT interface)

**Files:**
- Modify:
  - `backend/engine.py`: `TOPICS`/`INTERNAL_SOURCES`/`SOURCES`/`DIAGNOSTICS`/`SENSOR_STATUS_KEYS` (L20–85), `ingest` (L164), `_simulate` (L433), `_refresh_sensors` (L475), the sample point (L708), `state()` devices (L733)
  - `backend/main.py`: `VISION_TOPIC`, `/api/telemetry`, `TelemetryRequest`, `_receive_vision_metadata`, `stop_vision`
  - `backend/integrations.py`: imports of `TOPICS`, `_connected` subscriptions
- Tests: `tests/test_engine.py`, `tests/test_api.py`, `tests/test_integrations.py`, `tests/test_pc_vision.py`, `tests/test_vision_api.py`, `tests/test_vision_input_provenance.py`

**Interfaces:**
- Produces engine constants `VISION_SOURCE = "vision"`, `ENVIRONMENT_SOURCE = "pi_environment"`, `AUDIO_SOURCE = "pi_audio"`, `CHAIR_SOURCE`, `CHAIR_MOVEMENT_SOURCE`.
- `SOURCES` maps each source id to `(device_id, name, fields)`:
  - `vision` → `("vision", "Local pose camera", …)`
  - `pi_environment` → `("dht11", "Pi DHT11", …)`
  - `pi_audio` → `("microphone", "Pi I2S microphone", …)`
  - chair entries unchanged
- `engine.ingest()` is deleted. All input goes through `ingest_internal(source, payload, now, *, captured=None, valid_until=None)` and `clear_internal(source)`. `TOPICS` and `INTERNAL_SOURCES` are gone.
- Vision fields gain `lux_estimate`. Vision diagnostics gain `camera_moving: bool` and `tracker_state: set[str]`. Environment diagnostics and `sensor_status` are deleted.
- `sensors` gains `lux_estimate`. Diagnostics `camera_moving=True` forces `posture="UNKNOWN"` in `_refresh_sensors`.
- The sample point gains `lux_estimate`. Device entries lose the `topic` key.

- [ ] **Step 1: Write the failing tests** in `tests/test_engine.py`:
  - `test_ingest_only_accepts_internal_sources`: `engine.ingest_internal("focusguard/gateway/environment", {...}, now)` raises `ValueError`, and `hasattr(engine, "ingest")` is False.
  - `test_environment_and_audio_expire_independently`: ingest `pi_environment` at t=0 and `pi_audio` at t=10, then step at t=16 (default stale 15 s). Expect `temperature_c is None` and `noise_dbfs` not None.
  - `test_camera_moving_forces_unknown_posture`: vision `{posture: "SLOUCH", confidence: .9, person_detected: True, vision_available: True, fps: 15, camera_moving: True}` gives `sensors["posture"] == "UNKNOWN"`, and after 31 s no `POSTURE_WARNING`.
  - `test_lux_estimate_is_sampled_not_scored`: `lux_estimate=320.0` appears in the step sample point, and `score["components"]` has no light key.
  - In `tests/test_api.py`: `test_telemetry_route_removed` (POST `/api/telemetry` → 404 or 405).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `_simulate` emits `pi_environment` and `pi_audio` separately, plus `lux_estimate: 320.0` on vision. Simulated values stay labelled simulated through `devices[].simulated`.
  - `main.py` feeds vision with `ingest_internal(VISION_SOURCE, …)`. `ingest_pc_vision` keeps its demo-mode guard and `PC_VISION_FIELDS` gains the three new keys.
  - `MqttBridge._connected` subscribes to nothing. Its `_message` handler and `TOPICS` import go away; actuator publishing stays until Task 7.
  - Update the existing tests that post `/api/telemetry` or use the old topic strings to call `engine.ingest_internal` with the new ids.
- [ ] **Step 4:** Run the backend tests. Expected: all OK. Pyright `include` is unchanged, so it still reports 0 errors.
- [ ] **Step 5:** Commit: `refactor!: replace the desk MQTT topics with in-process sources`.

### Task 3: Typed engine core

**Files:**
- Modify `backend/models.py`, `backend/engine.py`, `backend/study_score.py`, `backend/storage.py`, `backend/config.py`, `backend/logging_config.py`, `backend/pyproject.toml` (pyright `include`)
- Tests: `tests/test_engine.py`, `tests/test_api.py`, and a new `tests/test_models.py`

**Interfaces (produced):**
- `class ScoreWeights(StrictModel)`: `noise`, `temperature`, `humidity`, `posture`, each `float` 0..1. A `model_validator` checks the sum is 1 ± 0.001.
- `class Settings(StrictModel)`: every key of today's `DEFAULT_SETTINGS`, with today's defaults, and each `RANGES` entry as `Field(ge=, le=)`.
  - Adds `quiet_dbfs: float = -50.0` (−90..0).
  - A `model_validator` requires `quiet_dbfs < noise_warning_dbfs`.
  - `weights: ScoreWeights`.
- `Settings.load(saved: JsonObject) -> Settings`: drops unknown keys. Any saved value that fails validation falls back to its default, one key at a time.
- Per-source payload models (`StrictModel`, every field optional and `None`-able, `allow_inf_nan=False`): `VisionPayload`, `EnvironmentPayload`, `AudioPayload`, `ChairOccupancyPayload` (`occupied: Literal[0, 1]`, bool rejected), `ChairMovementPayload`. Each also allows `device_id`, `timestamp` and `sequence`.
  - `SOURCES` maps the id to `SourceSpec(device_id: str, name: str, payload: type[StrictModel], sensor_fields: frozenset[str], diagnostic_fields: frozenset[str])`.
- TypedDicts: `SensorSnapshot` (every sensor key, values `float | bool | str | None`, `posture: PostureLabel`), `SessionRecord` (every key `_start_session` sets plus the persisted extras), `EventRecord`, `SamplePoint`, `EngineState` (the exact keys `state()` returns today), `ScoreResult`.
- `PostureLabel = Literal[...]` with the six fixed labels.
- `engine.settings: Settings`. `patch_settings(changes: JsonObject, now: float) -> Settings`. The API returns `settings.model_dump()`, so the JSON is unchanged except for the new `quiet_dbfs`.
- `study_score.calculate(sensors: SensorSnapshot, weights: ScoreWeights, quiet_dbfs: float) -> ScoreResult`.

- [ ] **Step 1: Write the failing tests:**
  - `test_settings_defaults_match_legacy`: `Settings().model_dump()` equals today's `DEFAULT_SETTINGS` plus `quiet_dbfs=-50.0`.
  - `test_saved_settings_bad_key_falls_back_per_key`: `Settings.load({"posture_warning_seconds": 5000, "noise_warning_seconds": 20, "light_target_lux": 300})` gives `posture_warning_seconds == 30.0`, `noise_warning_seconds == 20.0`, and no light key.
  - `test_quiet_must_be_below_warning`: `patch_settings({"quiet_dbfs": -10}, now)` with warning −20 raises `ValueError`.
  - `test_payload_rejects_unknown_bool_and_nan`: unknown key, `occupied=True` and `temperature_c=float("nan")` each raise `ValueError` from `ingest_internal`.
  - `test_score_uses_quiet_dbfs_setting`: with `quiet_dbfs=-40`, `noise_dbfs=-40` scores 100, −25 scores 50 and −10 scores 0.
  - `test_state_keys_unchanged`: the `state()` top-level keys equal the set the frontend fixture `frontend/src/test/fixtures.ts` uses, minus `actuator_ack`, which goes in Task 7.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `_ingest` validates through the source's payload model. `pydantic.ValidationError` is re-raised as `ValueError`, keeping today's engine-level messages ("Telemetry must be a JSON object", "Out-of-order telemetry rejected", the timestamp messages). Field-level messages may change; update only tests that asserted them.
  - Annotate every function and attribute in the listed modules.
  - `self.sources` becomes `dict[str, SourceObservation]`, a frozen dataclass with `data`, `seen`, `captured`, `valid_until` and `diagnostics`.
  - Add the listed modules to pyright `include`.
- [ ] **Step 4:** Run the backend tests and pyright. Expected: all OK, `0 errors`.
- [ ] **Step 5:** Commit: `refactor: type the engine core with strict pydantic settings and payload models`.

### Task 4: Hardware runtime: sensor pump, status, lifecycle

**Files:**
- Create `backend/hardware_runtime.py` and `tests/test_hardware_runtime.py`
- Modify `backend/main.py` (`Runtime.__init__`, `loop`, `lifespan`, `state`, `/api/mode`), `backend/config.py`, pyright `include`

**Interfaces:**
- Consumes `build_hardware(..., tolerant=True)` and `SensorWorker` (Task 1), plus `ENVIRONMENT_SOURCE`, `AUDIO_SOURCE` and `ingest_internal` (Tasks 2–3).
- Produces `class HardwareRuntime`:
  - `__init__(self, hardware: Hardware | None, *, tracking: bool, clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time, import_error: str | None = None)`
  - `from_env(cls, env: Mapping[str, str] = os.environ) -> HardwareRuntime`
  - `start() -> None`, `stop() -> None`
  - `pump(engine: FocusGuardEngine, now: float) -> bool`
  - `buzzer_off() -> None`
  - `snapshot() -> HardwareSnapshot`
  - properties `profile: str`, `servo: PanServo | None`, `buzzer: Buzzer | None`, `tracker: PanTracker | None`
- `HardwareSnapshot` (TypedDict): `{"profile": str, "parts": dict[str, PartStatus], "tracking": {"enabled": bool}}`. `PartStatus`: `{"status": Literal["ok", "stand_in", "unavailable"], "error": str | None}`.
- `state()["hardware"] = runtime.hardware.snapshot()`.

- [ ] **Step 1: Write the failing tests** (fake sensors and an injected clock):
  - `test_pump_ingests_new_readings_once`: one DHT reading pumped twice is ingested once. The captured epoch is `wall() - (clock() - reading.captured_at)`.
  - `test_pump_ignored_in_demo_mode`: the demo engine's `sources` has no `pi_environment` key.
  - `test_failing_sensor_ages_out_to_none` (Review Focus 3): one good reading, then the worker keeps failing; 16 s later `sensors["temperature_c"] is None`.
  - `test_failed_part_is_unavailable_and_others_work` (Review Focus 1): build with the servo raising. `snapshot()["parts"]["servo"]["status"] == "unavailable"`, tracking is disabled, and the mic reading is still pumped.
  - `test_import_error_degrades`: `HardwareRuntime(None, tracking=False, import_error="No module named numpy")` gives every part `unavailable` and `pump` returns False.
  - `test_switch_to_demo_turns_buzzer_off`: a `/api/mode` hardware→demo call records `("off",)` on a `LoggingBuzzer`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `from_env` imports `backend.hardware.factory` lazily, so an `ImportError` gives `import_error`.
  - Profile comes from `detect_profile(env)`.
  - `tracking` comes from env `PAN_TRACKING` (`1|0`). The default is `1` only when the profile is `pi` and `servo` is not in `errors`. A `LoggingServo` always forces tracking off.
  - Part status: `stand_in` for a laptop fake by profile, `unavailable` for anything in `errors`, `ok` otherwise.
  - `Runtime` builds it, calls `pump` at the top of `loop()` (inside the existing try), `start()` in `lifespan` and `stop()` at shutdown after `stop_vision`.
- [ ] **Step 4:** Run the backend tests and pyright. Expected: all OK, `0 errors`.
- [ ] **Step 5:** Commit: `feat: run the Pi sensors in-process through a hardware runtime`.

### Task 5: Vision service on `FrameSource`, with pan tracking

**Files:**
- Modify `backend/vision/service.py` (`_OpenCVCamera`, `_PiCamera`, `_camera_factory` L54–105, `_MediaPipeInference.detect`, `_render_preview`, `LocalVisionService.__init__`/`_start`/`_run`, `observation_metadata`), `backend/main.py` (pass `profile`, `tracker` and `servo` from `HardwareRuntime`), pyright `include`
- Tests: `tests/test_vision_service.py`, `tests/test_pc_vision.py`, and a new `tests/test_vision_tracking.py`

**Interfaces:**
- `_camera_factory(index: int, profile: str) -> FrameSource`:
  - `pi` → `PiCameraSource` with the factory's env parsing.
  - `laptop` → `OpenCVCameraSource`, raising `OSError("Camera {index} could not be opened. …")` (today's text) when `isOpened()` is false.
  - `CAMERA_BACKEND` is removed; `HARDWARE_PROFILE` replaces it.
- `LocalVisionService(on_metadata, on_unavailable=None, *, camera_factory=None, inference_factory=None, profile: str = "laptop", tracker: PanTracker | None = None, servo: PanServo | None = None)`.
- `_MediaPipeInference.detect(rgb: NDArray[np.uint8], timestamp_ms: int) -> PoseLandmarks` (a TypedDict). The browser path converts the BGR from `decode_jpeg` to RGB. `_render_preview` converts RGB to BGR before drawing.
- Metadata from native frames adds `lux_estimate` (from `Frame`, `None` while moving), `camera_moving` and `tracker_state`. The last two are present only when a tracker is set. Browser frames add none of them.

- [ ] **Step 1: Write the failing tests** (fake `FrameSource`, fake inference, `LoggingServo`, `PanTracker`):
  - `test_moving_camera_skips_classifier_and_reports_unknown`: while `tracker.update` returns `camera_moving=True` or `servo.busy_until > now`, `classifier.update` is not called and the metadata has `posture == "UNKNOWN"`, `camera_moving is True`, `lux_estimate is None`.
  - `test_tracker_receives_classifier_subject`: with two poses and the classifier choosing index 1, the tracker error is computed from pose 1.
  - `test_laptop_profile_never_gates_posture` (Review Focus 2): with `tracker=None`, no metadata contains `camera_moving`, and posture comes from the classifier.
  - `test_stop_releases_servo_and_resets_tracker`: stopping mid-pulse records `("release",)` and the tracker state returns to `IDLE`.
  - `test_ten_failed_reads_raise_disconnect`: nine `None` reads are skipped and the tenth in a row sets `status == "error"` with today's disconnect message.
  - Update `camera_factory.assert_called_once_with(0, "opencv")` → `(0, "laptop")` and move the fake camera to the `FrameSource` interface.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement the per-frame order**, which mirrors `../pi_hub/bench/loop.py` L84–124:
  1. Compute `moving = last_output.camera_moving or servo.busy_until > now`.
  2. If not moving, run `classifier.update` and take its subject index. Otherwise keep the last observation result and update only fps, inference_ms and frames.
  3. Fall back to `choose_subject` when there is no subject index.
  4. Compute `tracking_error(subject_center_x(...))` and call `tracker.update`.
  5. Apply the action to the servo: `pulse`, `brake` or `release`.
  6. Publish metadata.

  Calibration samples are collected only on frames that are not moving, so skipping the classifier covers that. Wrap mediapipe in a typed `Protocol` and add `vision/service.py` to pyright `include`.
- [ ] **Step 4:** Run the backend tests and pyright. Expected: all OK, `0 errors`.
- [ ] **Step 5:** Commit: `feat: drive the pan tracker from the local vision service`.

### Task 6: `EventType` enum and the warning-rule table

**Files:**
- Create `backend/events.py` (the enum), `backend/rules.py` and `tests/test_rules.py`
- Modify `backend/engine.py` (`event()`, `_warn` L618, the rule calls in `step()` L696–704, the `state()` break fields L748–751, every `self.event("…")` call), `backend/integrations.py` (`SUMMARY_CREATED`), pyright `include`

**Interfaces:**
- `class EventType(StrEnum)` lists exactly today's 18 values:
  - `SESSION_STARTED`, `SESSION_ENDED`, `SESSION_PAUSED`, `SESSION_RESUMED`
  - `BREAK_STARTED`, `BREAK_FINISHED`
  - `SETTINGS_UPDATED`, `DEMO_SCENARIO`, `MODE_CHANGED`, `VISION_SOURCE_CHANGED`, `VISION_INPUT_CHANGED`
  - `VISION_OFFLINE`, `VISION_ONLINE`
  - `SUMMARY_CREATED`
  - `POSTURE_WARNING`, `NOISE_WARNING`, `BREAK_REMINDER`, `EYE_BREAK_REMINDER`
- `engine.event(event_type: EventType, …)`.
- `@dataclass(frozen=True) class RuleContext`: `sensors: SensorSnapshot`, `session: SessionRecord | None`, `settings: Settings`, `present: bool`, `active: bool`, `score: ScoreResult`.
- `@dataclass(frozen=True) class WarningRule`: `key: EventType`, `condition: Callable[[RuleContext], bool]`, `duration_setting: str | None` (None fires immediately), `message: str`, `beeps: bool = True`, `session_counter: str | None = None`, `requires_session: bool = False`.
- `WARNING_RULES: tuple[WarningRule, ...]` holds four rules, in today's order, with today's messages copied verbatim from `engine.py` L697–704:
  - `POSTURE_WARNING`: `posture_warning_seconds`, `session_counter="slouch_events"`
  - `NOISE_WARNING`: `noise_warning_seconds`
  - `BREAK_REMINDER`: None, `requires_session=True`
  - `EYE_BREAK_REMINDER`: None, `requires_session=True`
- `break_interval_seconds(settings: Settings, score: ScoreResult) -> float` (the 0.8 adaptation when `adaptive_reminders` is on and the score is below 60). Both `BREAK_REMINDER` and `state()` use it.
- `engine._warn(rule: WarningRule, ctx: RuleContext, now: float) -> bool` keeps the debounce, cooldown and `self.rules` status exactly as today. It returns whether the rule fired.

- [ ] **Step 1: Write the failing tests:**
  - `test_event_type_values_match_legacy_strings`: `{e.value for e in EventType}` equals the 18 strings above.
  - `test_rule_table_contains_current_warnings`: keys and messages match.
  - `test_session_counter_incremented_from_rule`
  - `test_adaptive_break_interval`: score 55 gives 0.8 × the interval; 65 gives 1.0×.
  - `test_rule_status_shape_unchanged`: each entry of `state()["rules"]` has the keys `id`, `active`, `elapsed_seconds`, `threshold_seconds`, `cooldown_remaining_seconds`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. No key-name checks remain in `_warn`.
- [ ] **Step 4:** Run the backend tests and pyright. Expected: all OK (the existing warning tests unchanged), `0 errors`.
- [ ] **Step 5:** Commit: `refactor: move warnings into a typed rule table with an EventType enum`.

### Task 7: Event sinks (MQTT, buzzer); slim the MQTT bridge

**Files:**
- Create `backend/sinks.py` and `tests/test_sinks.py`
- Modify `backend/engine.py` (`__init__`, `event()`, `_warn`, `_actuate`), `backend/integrations.py` (`MqttBridge`: remove `publish`, `seen_events`, `last_ack`, the config and actuator publishing and `stop()`'s actuator command; add `publish_event`), `backend/main.py` (`loop` no longer calls `mqtt.publish`; register the sinks; drop `state["actuator_ack"]`), `tests/test_integrations.py`, pyright `include`

**Interfaces:**
- `class EventSink(Protocol): def handle(self, event: EventRecord) -> None`. The engine gets `FocusGuardEngine(..., sinks: Sequence[EventSink] = ())` and `add_sink(sink: EventSink) -> None`.
- `engine.event()` saves through `store.save_event` first. It then calls each sink inside `try/except Exception`, logging `sink=<ClassName>` at WARNING.
- A warning event that fires carries `beep: bool = rule.beeps and settings.buzzer_enabled and ctx.active`. When `beep` is true, `buzzer_until = now + 1.0`, so `actuators["buzzer"]` keeps its meaning: "a beep was issued within the last second".
- `MqttEventSink(bridge: MqttBridge)` publishes hardware-mode events: it calls `bridge.publish_event(event)` only when `event["mode"] == "hardware"`. `MqttBridge.publish_event(event: EventRecord) -> None` sends `focusguard/system/event`, QoS 1, not retained, when connected, and drops the event otherwise.
- `BuzzerSink(buzzer: Buzzer)`: when `event.get("beep") is True and event["mode"] == "hardware"`, calls `buzzer.beep(count=2, on_s=0.12, off_s=0.08)` (pi_hub's alert pattern).

- [ ] **Step 1: Write the failing tests:**
  - `test_failing_sink_does_not_break_others` (Review Focus 4)
  - `test_buzzer_sink_only_beeps_flagged_hardware_events` (Review Focus 5): no beep when absent, with no active session, in demo mode or with `buzzer_enabled=False`. Exactly one `beep(2, .12, .08)` for a hardware posture warning during an active, present session.
  - `test_mqtt_sink_publishes_each_event_once`
  - `test_bridge_publishes_no_actuator_or_config_topic`: a fake paho client only ever sees `focusguard/system/event`.
  - `test_state_has_no_actuator_ack`
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Type `integrations.py` fully, including `InfluxWriter` and `SummaryService` with a typed `Protocol` over the boto3 client. Add `sinks.py` and `integrations.py` to pyright `include`.
- [ ] **Step 4:** Run the backend tests and pyright. Expected: all OK, `0 errors`.
- [ ] **Step 5:** Commit: `feat: fan events out to MQTT and buzzer sinks`.

### Task 8: Rest of the backend strict; outputs, frontend, infrastructure

**Files:**
- Backend:
  - `backend/main.py`, `backend/chair.py` and the rest of `backend/vision/*.py` become strict.
  - pyright `include = ["."]`, which covers all of `backend/`.
  - `InfluxWriter.line` and the CSV export gain `lux_estimate`.
- Frontend:
  - `frontend/src/lib/types.ts`: drop `actuator_ack` and `device.topic`; add `hardware: HardwareSnapshot`, `sensors.lux_estimate` and `settings.quiet_dbfs`.
  - `lib/settings-schema.ts` (+ test): `quiet_dbfs` −90..0.
  - `pages/DevicesPage.tsx` (+ test): cards for Smart Chair, Pi DHT11, Pi I2S microphone, Local vision (the tracker state plus "Light (estimate) N lux" or "Light estimate unavailable"), Pan servo and Buzzer. The last two show `hardware.parts` status and error. No MQTT topic line except for the chair.
  - `src/test/fixtures.ts`.
- Infrastructure:
  - `infrastructure/mosquitto/acl`: remove `user gateway` and the backend's `focusguard/actuator` and `focusguard/config` lines.
  - `infrastructure/setup.py` and the compose files: drop anything that creates the `gateway` user.
  - `infrastructure/grafana/dashboards/*.json`: remove panels on removed fields.
- Delete `evaluation/latency_capture.py` and its `evaluation/README.md` section.

- [ ] **Step 1: Write the failing tests:**
  - `test_csv_export_columns`: the history CSV header contains `lux_estimate` and none of `topic`, `pressure_hpa`, `lux`.
  - `test_influx_line_fields`: includes `lux_estimate`.
  - Frontend tests: the Devices page shows the six cards, "Light (estimate)", and a servo marked unavailable with its error. The Settings page shows a `quiet_dbfs` control.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Wrap `cv2` and mediapipe use in `vision/` behind typed helpers. OpenCV ships its own stubs, so `cast` only where those stubs return `Any`. Typing `posture.py` and `head_bow.py` is annotation only and must not change behaviour; `tests/test_posture*.py` and `test_head_bow.py` must stay green unchanged.
- [ ] **Step 4: Verify:**
  - Backend tests and pyright (`include = ["."]`): all OK, `0 errors`.
  - Frontend checks: pass.
  - `npm --prefix frontend ci && npm --prefix frontend run build`: success.
  - `grep -rn "focusguard/gateway\|actuator_state\|focusguard/actuator\|api/telemetry\|CAMERA_BACKEND" --include=*.py --include=*.ts --include=*.tsx --include=*.json --include=acl . | grep -v node_modules`: no hits.
- [ ] **Step 5:** Commit: `refactor!: type the whole backend strictly and show the Pi hardware in outputs and UI`.

### Task 9: Documentation

**Files:**
- `README.md`
- `docs/{ARCHITECTURE,HARDWARE,REQUIREMENTS,DEMO,PC_CAMERA,VERIFICATION}.md`
- `backend/API.md`
- `evaluation/README.md`
- Every FocusGuard entry in the workspace's `../STALE_DOCS.md`
- The workspace `../CLAUDE.md`, which is not in git (edit it, don't commit it):
  - the pi_hub section, now describing the MediaPipe bench, with `pi_sensor_hub.py` and YOLO as the old prototype
  - the architecture block, with no gateway MQTT topics
  - the FocusGuard commands, adding pyright and `HARDWARE_PROFILE`

- [ ] **Step 1: Rewrite the listed passages to match the real hardware** (spec §2).
  - **`docs/HARDWARE.md`** gains:
    - the DHT11 on BCM4
    - the I2S mic
    - the pan servo on BCM13 with `dtoverlay=pwm,pin=13,func=4`
    - the buzzer on BCM24
    - the apt packages (`python3-picamera2 python3-lgpio libportaudio2`)
    - `uv venv --system-site-packages --python /usr/bin/python3`
    - `--extra vision --extra hardware`
    - `HARDWARE_PROFILE` and `PAN_TRACKING`
  - **`backend/API.md`:** `/api/telemetry` is removed, and `state.hardware` and `quiet_dbfs` are documented.
  - **Hardware numbers:** none, beyond pointing to `../pi_hub/docs/BENCH_RESULTS.md`.
- [ ] **Step 2: Verify.** `grep -rniE 'focusguard/gateway|actuator_state|api/telemetry|CAMERA_BACKEND|latency_capture' --include=*.md .` returns only lines marked historical.
- [ ] **Step 3:** Commit: `docs: describe the in-process Pi hardware and strict typing`.

### Task 10: End-to-end check on the Pi (the user runs it)

- [ ] On the Pi: install as described in `docs/HARDWARE.md`, then start the backend with `HARDWARE_PROFILE=pi FOCUSGUARD_MODE=hardware`.
  - The Devices page shows the DHT11, mic, camera/tracker, servo and buzzer live.
  - Sitting starts a session.
  - Slouching for 30 s gives a posture warning with a double beep.
  - Moving sideways makes the camera follow, with posture `UNKNOWN` while it moves.
- [ ] Record the results in `docs/VERIFICATION.md`, with the date, and reference `../pi_hub/docs/BENCH_RESULTS.md` for the numbers.

---

## Calls made in this refresh (check these)

1. **Desk inputs are in-process only.** `POST /api/telemetry` is removed along with the gateway topics (spec §3, "one program"). Tests inject through `engine.ingest_internal`.
2. **`ingest_internal` and `clear_internal` keep their names.** P3's `SourceRegistry` renames them, so renaming now would be churn.
3. **The environment source splits into `pi_environment` and `pi_audio`**, because the DHT11 (2 s) and the mic (1 s blocking capture) go stale independently.
4. **Pan tracking runs only with a real servo** (`pi` profile, servo built without error, `PAN_TRACKING` not `0`). A laptop never sees `camera_moving`.
5. **Sensors run in both modes but are ingested only in hardware mode.** The buzzer beeps only for hardware-mode events, as the MQTT actuator did before.
6. **`quiet_dbfs` default −50** (today's constant), so scores stay at `VERSION` 2.
7. **No `noise_state` field and no simulator `dark` scenario** (YAGNI; they were in the old plan, and nothing reads them).
8. **Typing:** pyright strict ratchets through `include`. Tests are excluded, as in `chair/`. There is no `py.typed` and no `--verifytypes`, because the backend is an application, not a library. Ruff is not added; ask if you want it.
9. **The engine state stays dict-shaped JSON, described by TypedDicts.** Settings and payloads become frozen pydantic models. The JSON the API returns keeps its shape, except for the removals listed.
10. **The buzzer pattern** on a warning is pi_hub's 2 × 0.12 s.
