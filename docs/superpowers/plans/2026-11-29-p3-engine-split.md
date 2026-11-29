# P3 Engine Split Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split `FocusGuardEngine` (`backend/engine.py`, 855 lines) into small components that each have their own tests. Along the way, rename the stale `vision_source: "gateway"` id with a data migration, give the posture classifier records real types, type the rule durations, and make the Smart Chair card show why the chair is not connecting.

**Architecture:** A new package, `backend/core/`, holds `SourceRegistry`, `PresenceTracker`, `SessionTracker` and `OutputBus`. `RuleEngine` goes into the existing `backend/rules.py`. Scoring stays in `backend/study_score.py`. `FocusGuardEngine` becomes a façade: it owns the single `RLock`, the mode, the vision source and the simulator, and `step()` calls the components in a fixed order. The components hold no locks and never call back into the engine; they talk to it only through plain values and one `EventEmitter` callable.

**Tech Stack:**
- Python 3.11+ (the Pi runs 3.13), FastAPI, pydantic v2 strict models, SQLite, `unittest`, pyright strict.
- React/TypeScript dashboard (Vite, Vitest).
- `chair-mqtt` 1.2.0 (wheel pinned in `backend/pyproject.toml`).

**Spec:** `docs/superpowers/specs/2026-11-28-pi-hub-focusguard-integration-design.md` §7 (P3), read together with its §6.0.
- **User override (2026-11-29):** the spec's "keep `state()` and API responses unchanged" rule is lifted.
- The only API changes this plan makes:
  - the `vision_source` value `gateway` → `hardware_camera`;
  - the session `end_reason` value `gateway_restart` → `backend_restart`;
  - new Smart Chair snapshot fields: `error`, `hint`, `connecting_since`;
  - a new chair status value: `unreachable`.
- Make no other API change.

**Where to work:** create a worktree from `master` at `98650fa`: `git worktree add ../fg-engine-p3 -b refactor/engine-p3 master`. Run every command from its root.

## Global Constraints

- Posture labels are fixed: `GOOD`, `SLOUCH`, `LEAN_FORWARD`, `LEAN_LEFT_RIGHT`, `NO_PERSON`, `UNKNOWN`.
- Low-confidence, stale, ambiguous-subject or moving-camera vision never produces a posture warning. Missing data is never treated as 0.
- Privacy: camera frames and landmarks stay local and never reach SQLite, Influx, CSV, MQTT, logs or the cloud. `session_aggregates()` stays the whole cloud allowlist.
- Chair data reaches FocusGuard only through `chair_mqtt.ChairClient` (`backend/chair.py`). FocusGuard never subscribes or publishes to `smartchair/v1/...` itself. Do not change the `chair/` repo in this plan.
- Do not reintroduce Node A/B, PIR, ESP32 code, a `raspberry_pi/` gateway, lamp, fan, a light/lux sensor, a distance sensor, `/api/actuators` or `POST /api/telemetry`. `lux_estimate` stays display-only and is never scored.
- Behaviour is unchanged apart from the renamed ids listed under **Spec**. The golden test from Task 2 must pass unchanged from Task 3 through Task 7.
- All time enters through `now`. Components never call `time.time()`.
- `FocusGuardEngine.lock` is the only lock in the decision path. Components are not thread-safe and are only called while that lock is held.
- Strict typing:
  - `uv run --project backend --locked pyright -p backend` must report `0 errors` after every task.
  - New code uses no `Any` and no `# type: ignore` / `# pyright: ignore`, except at an untyped third-party boundary, with a reason comment.
  - Decoded JSON is `JsonObject`, narrowed through `backend/_narrow.py`.
- Required checks before each commit:
  - `uv run --project backend --locked python -m unittest discover -s tests -v`. The baseline is 549 OK with 1 skipped; the count only grows.
  - pyright, as above.
  - For tasks that touch `frontend/`: `npm --prefix frontend run typecheck && npm --prefix frontend test && npm --prefix frontend run build`.
  - Frontend lint has 50 existing problems, in `PcCameraPanel.tsx`, `usePcCamera.ts` and `ToastProvider.tsx`. Add no new ones.
- Commits: one or more per task, using conventional-commit subjects. End each message with the attribution trailer the executing session is given.
- Don't state hardware measurements. Simulated values stay labelled simulated.

## Review Focus

1. **Existing databases.** A database with rows from before the migration (the Pi's `backend/data/focusguard.sqlite3` has `vision_source: "gateway"` samples, sessions and events) must upgrade on first start. Starting again must not change anything. History and session views must still group old rows with new hardware-camera rows. Pinned in Task 1.
2. **Mode switch in the middle of a session after the split.** Switching hardware → demo while a session is ACTIVE with a running warning timer must:
   - end the session with `mode_changed`;
   - clear every source;
   - clear the rule timers and cooldowns;
   - reset presence;
   - turn the buzzer flag off.
   This must match the pre-split behaviour exactly. Pinned in Task 2 (golden) and Task 7.
3. **Exactly one Influx write per sample.** After Influx becomes an `OutputBus` sample listener, a sample produced from each of the three paths (the runtime loop, the vision callback, the chair adapter) is enqueued exactly once. Pinned in Task 3.
4. **A failing sink or sample listener.** Each one is isolated and logged on one line with `Type: message`. It never stops `step()` and never loses the stored event or sample. Pinned in Task 3.
5. **Clock regression.** `step(now)` with `now < last_step` still raises `ValueError` and counts `clock_regressions`, and leaves every component's state unchanged. Pinned in Task 7.

---

### Task 1: Rename `vision_source` "gateway" → "hardware_camera" with a data migration

**Files:**
- Modify:
  - `backend/models.py`: add the `VisionSource`, `VisionInput` and `Mode` literals, and use them where `vision_source: str`, `vision_input: str | None` and `mode: str` appear in `SessionRecord`, `EventMetadata`, `EventRecord`, `SamplePoint` and `EngineState`.
  - `backend/engine.py`: lines 146-147, 179, 197, 385 and 447.
  - `backend/integrations.py`: lines 146 and 172.
  - `backend/storage.py`: the migration.
  - `backend/API.md`.
- Modify (frontend):
  - `frontend/src/lib/types.ts`
  - `frontend/src/lib/studyConditions.ts`
  - `frontend/src/lib/vision/usePcCamera.ts`
  - `frontend/src/pages/SessionsPage.tsx`
  - `frontend/src/pages/AnalyticsPage.tsx`
  - `frontend/src/components/PcCameraPanel.tsx`
  - `frontend/src/App.tsx`, the `/devices` description
  - their tests
- Test: `tests/test_storage_migration.py` (new), plus the existing tests that assert `"gateway"`: `tests/test_engine.py`, `tests/test_vision_api.py`, `tests/test_integrations.py`, `tests/test_pc_vision.py`, `frontend/src/pages/DevicesPage.test.tsx` and `frontend/src/components/PcCameraPanel.test.tsx`.

**Interfaces:**
- Produces, in `backend/models.py`:
  - `VisionSource = Literal["simulated", "pc_camera", "hardware_camera"]`
  - `VisionInput = Literal["python_backend", "pc_camera"]`
  - `Mode = Literal["demo", "hardware"]`
  - `VISION_SOURCES: frozenset[VisionSource]`
- Produces, in `backend/storage.py`:
  - `SCHEMA_VERSION = 1`
  - `Store.__init__` runs `_migrate()`, which upgrades the `PRAGMA user_version` 0 database to 1 inside one transaction.

- [ ] **Step 1: Write the failing migration tests** in `tests/test_storage_migration.py`.
  - Build a version-0 database with raw `INSERT`s:
    - one sample, `{"vision_source": "gateway", "mode": "hardware"}`;
    - one session, `{"id": "s1", "vision_source": "gateway", "end_reason": "gateway_restart", "mode": "hardware"}`;
    - one event, `{"id": "e1", "vision_source": "gateway", "mode": "hardware"}`;
    - one demo sample, `{"vision_source": "simulated"}`.
  - `test_migration_renames_gateway_rows`: after `Store(path)`:
    - `history()[0]["vision_source"] == "hardware_camera"`;
    - `get_session("s1")["vision_source"] == "hardware_camera"` and `["end_reason"] == "backend_restart"`;
    - `events()[0]["vision_source"] == "hardware_camera"`;
    - the demo row still says `"simulated"`;
    - `PRAGMA user_version` is 1.
  - `test_migration_is_idempotent`: opening the same file a second time leaves every row byte-identical to the first open.
  - `test_fresh_database_starts_at_current_version`: a new `:memory:` store reports `user_version == 1`.
- [ ] **Step 2: Run them.** `uv run --project backend --locked python -m unittest tests.test_storage_migration -v` should fail, because there is no migration.
- [ ] **Step 3: Implement `Store._migrate()`.**
  - Read `PRAGMA user_version`. If it is 0, run these with `json_set` / `json_extract`:
    - `UPDATE samples SET data=json_set(data,'$.vision_source','hardware_camera') WHERE json_extract(data,'$.vision_source')='gateway'`;
    - the same `vision_source` update on `sessions` and `events`;
    - on `sessions`, `json_set(data,'$.end_reason','backend_restart')` where `end_reason='gateway_restart'`.
  - Then set `PRAGMA user_version=1`, all inside `with self.connection:`.
- [ ] **Step 4: Rename the id everywhere.**
  - `engine.py`:
    - hardware mode uses `"hardware_camera"`, and the "legacy id" comment is removed;
    - `_effective_vision_input` maps `"hardware_camera"` → `"python_backend"`;
    - `_recover_sessions` writes `end_reason = "backend_restart"`;
    - `event()` validates against `VISION_SOURCES`.
  - `integrations.py`: both Influx sets use `VISION_SOURCES`.
  - Frontend:
    - `VisionSource` is `'simulated' | 'pc_camera' | 'hardware_camera'`;
    - the `studyConditions.ts` label is `hardware_camera: 'Desk camera'`, and the fallbacks for missing `vision_source` in hardware mode become `'hardware_camera'`;
    - `SessionsPage` shows `'Desk camera'`;
    - `usePcCamera` compares against `'hardware_camera'`.
  - Stale UI copy:
    - `App.tsx` `/devices` description becomes "The Smart Chair, the Pi's desk sensors and camera, and a connected view of your space.";
    - `AnalyticsPage` "Publisher to gateway latency" becomes "Ingestion latency", and "Reported by your local vision gateway." becomes "Reported by the backend camera.";
    - `PcCameraPanel` "from your gateway" becomes "from the Pi".
  - `backend/API.md`: document the new value, and note that old Influx points keep `vision_source="gateway"`, since Influx is not migrated.
- [ ] **Step 5: Run the backend and frontend checks.** Run `grep -rn "\"gateway\"\|'gateway'\|gateway_restart" backend frontend/src tests --include=*.py --include=*.ts --include=*.tsx`. The only hits allowed are the migration code and its tests.
- [ ] **Step 6: Commit** `refactor!: rename the hardware vision source to hardware_camera and migrate stored rows`.

### Task 2: Golden characterization test for the engine

**Files:**
- Create:
  - `tests/engine_golden.py`: the scenario script plus a `--write` entry point.
  - `tests/fixtures/engine_golden.json`
  - `tests/test_engine_golden.py`

**Interfaces:**
- Produces: `tests.engine_golden.run_script() -> list[JsonObject]`. Later tasks rerun it, and it must stay equal to the fixture.

- [ ] **Step 1: Write `run_script()`.**
  - Make a `FocusGuardEngine(Store(":memory:"), mode="demo", now=1_000.0)` and drive it with a fixed clock (1 s ticks) through this sequence. After each phase, append a normalized record.
    1. Normal demo for 5 s, so a session auto-starts.
    2. `set_scenario("slouch")` for `posture_warning_seconds + 2` s, so a posture warning fires.
    3. Wait until the cooldown is half over, to check the second warning is suppressed.
    4. `"noisy"` long enough for a noise warning.
    5. `"away"` past `occupancy_pause_seconds`, so the session pauses.
    6. `"normal"`, so the session resumes.
    7. `control("break")` for 10 s, then `control("finish_break")`.
    8. `"camera_offline"` for 3 s, then `"normal"`, giving VISION_OFFLINE then VISION_ONLINE.
    9. `set_vision_source("pc_camera")`, then `ingest_pc_vision` with a confident GOOD payload for 3 s.
    10. Back to `"simulated"`.
    11. `set_mode("hardware")`, feeding `ingest_internal` for `pi_environment`, `pi_audio`, `smartchair` occupancy plus movement, and `vision` with `camera_moving: True` for 2 s, then `False` with a SLOUCH pose past the debounce.
    12. `set_mode("demo")`.
    13. `control("end")`.
  - **Normalization:**
    - Each record is `{"state": state(now) with "events" removed and every "id"/"session_id" replaced by its first-seen ordinal, "events": [(event_type, severity, beep, session ordinal) for events stored since the last record], "samples": number of sample points returned since the last record, "warning_counts": observed_metrics()["warning_counts"]}`.
    - Strip `last_seen`, `vision_last_seen` and `now`, or compute them from the injected clock so they are deterministic.
- [ ] **Step 2: Generate the fixture** with `uv run --project backend --locked python -m tests.engine_golden --write`.
  - Read the diff of `tests/fixtures/engine_golden.json` and check it against expectations: a posture warning with `beep: true` in hardware only if `buzzer_enabled`, a session pause and resume, `mode_changed` ending the session, and no warning while `camera_moving` is true.
  - Fix the script, not the fixture, if anything looks wrong.
- [ ] **Step 3: Write `test_engine_golden.py`** with `test_engine_behaviour_matches_golden`, which asserts `run_script() == json.load(fixture)`. It must pass on the unsplit engine.
- [ ] **Step 4: Commit** `test: pin engine behaviour with a golden scenario run`.

### Task 3: `OutputBus`: events, sinks, samples and the buzzer pulse

**Files:**
- Create: `backend/core/__init__.py` (empty) and `backend/core/outputs.py`.
- Modify:
  - `backend/engine.py`: `event()`, `add_sink()`, the sample block of `step()`, and `buzzer_until`/`actuators` go through the bus.
  - `backend/main.py`: register `influx.enqueue` once as a sample listener, and remove the three `if point: self.influx.enqueue(point)` sites.
  - `backend/chair.py`: drop the `on_point` parameter and its call.
- Test: `tests/test_outputs.py` (new), plus updates to `tests/test_chair.py`, `tests/test_sinks.py` and `tests/test_api.py` for the removed `on_point`.

**Interfaces:**
- Produces, in `backend/core/outputs.py`:
  - `@dataclass(frozen=True) class EventContext: mode: Mode; vision_source: VisionSource; vision_input: VisionInput | None`
  - `class EventEmitter(Protocol): def __call__(self, event_type: EventType, message: str, now: float, severity: str = "info", **metadata: Unpack[EventMetadata]) -> EventRecord: ...`
  - `SampleListener = Callable[[SamplePoint], None]`
  - `class OutputBus`:
    - `__init__(self, store: Store, context: Callable[[], EventContext], sinks: Sequence[EventSink] = ())`
    - `add_sink(sink: EventSink) -> None`
    - `add_sample_listener(listener: SampleListener) -> None`
    - `emit(...)`, with the same signature as `EventEmitter` and the same validation and logging as today's `FocusGuardEngine.event`
    - `record_sample(now: float, session_id: str | None, point: SamplePoint) -> None`: `store.sample`, then each listener in its own `try/except`, logged like sinks
    - `buzzer: BuzzerPulse`
  - `class BuzzerPulse`:
    - `until: float = 0.0`
    - `pulse(now: float) -> None`, which sets `until = now + 1.0`
    - `on(now: float, *, enabled: bool, active: bool) -> bool`
    - `reset() -> None`
- `FocusGuardEngine.event(...)` stays as a one-line delegate to `self.outputs.emit`, because `main.py`, `chair.py` and tests call it. `FocusGuardEngine.add_sink` delegates too. `FocusGuardEngine.add_sample_listener` is new.
- `ChairAdapter.__init__(engine, client, settings=None, status=None, error=None)` and `ChairAdapter.from_env(engine)` lose `on_point`. The `_feed` method still calls `engine.step(...)`, but ignores the returned point.

- [ ] **Step 1: Write the failing tests** in `tests/test_outputs.py`:
  - `test_emit_stores_before_sinks_and_survives_a_failing_sink`: a sink that raises `RuntimeError("boom")` is followed by a recording sink. The event is in the store, the second sink got it, and one WARNING log line contains `RuntimeError: boom`.
  - `test_failing_sample_listener_keeps_the_sample`: same pattern for `record_sample`.
  - `test_emit_rejects_unknown_vision_source`
  - `test_buzzer_pulse_is_bounded_to_one_second`: `pulse(10)`; `on(10.5, enabled=True, active=True)` is true; `on(11.0, ...)` is false; `enabled=False` is false.
  - `test_each_sample_path_enqueues_influx_once` (Review Focus 3), in `tests/test_api.py`. Build a `Runtime` with a recording listener in place of Influx, then:
    - drive one loop tick;
    - drive one `_receive_vision_metadata` in hardware mode;
    - drive one chair `_feed`.
    Each must produce exactly one listener call per returned sample point.
- [ ] **Step 2: Run them.** `uv run --project backend --locked python -m unittest tests.test_outputs -v` should fail with an ImportError.
- [ ] **Step 3: Implement `backend/core/outputs.py`** and switch the engine, `main.py` and `chair.py` over to it.
- [ ] **Step 4: Run all checks.** The golden test must still pass.
- [ ] **Step 5: Commit** `refactor: move events, samples and the buzzer pulse into OutputBus`.

### Task 4: `SourceRegistry`: ingest, freshness and the sensor snapshot

**Files:**
- Create: `backend/core/sources.py`.
- Modify: `backend/engine.py`. Move `_ingest_checked`, `_ingest`, `_expiry`, `_fresh`, `_refresh_sensors`, `_pc_camera_present`, the helpers `_float`, `_flag`, `_posture`, `_occupied` and `numeric`, and the telemetry metrics.
- Test: `tests/test_sources.py` (new).

**Interfaces:**
- Produces:
  - `class SourceMetrics(TypedDict): telemetry_messages: int; invalid_messages: int; latencies_ms: list[float]`
  - `class SourceRegistry`:
    - `__init__(self, settings: Callable[[], Settings])`
    - attributes `observations: dict[str, SourceObservation]`, `metrics: SourceMetrics`, `last_error: str | None`
    - `ingest(source: str, payload: object, now: float, *, captured: float | None = None, valid_until: float | None = None) -> IngestAck`. It raises `ValueError` with today's messages and counts invalid messages. `IngestAck` moves here and is re-exported from `engine.py`.
    - `clear(source: str) -> None`, which raises `ValueError("Unknown source")` for an unknown id
    - `clear_all() -> None`
    - `reset_metrics() -> None`
    - `expiry(obs: SourceObservation) -> float`
    - `fresh(obs: SourceObservation | None, now: float) -> bool`
    - `valid_until(now: float) -> float`: the minimum expiry of the fresh observations, or `now` if there are none
    - `vision() -> SourceObservation | None`
    - `pc_camera_present(now: float) -> bool`
    - `snapshot(now: float, *, pc_camera: bool) -> SensorSnapshot`: today's `_refresh_sensors` logic, returned rather than assigned
- `FocusGuardEngine` keeps these public members:
  - `ingest_internal` and `clear_internal`, which take the engine lock and delegate;
  - a read-only property `sources -> Mapping[str, SourceObservation]` (tests read it);
  - `ingest_pc_vision`, with unchanged checks.
- `FocusGuardEngine.metrics` becomes a read-only property that merges `SourceMetrics`, `clock_regressions` (still on the engine) and `warning_counts` (from Task 6; until then, still on the engine).

- [ ] **Step 1: Write the failing tests** in `tests/test_sources.py`. These move or duplicate today's `test_engine` source cases onto the registry directly:
  - `test_partial_snapshot_does_not_keep_omitted_reading_fresh`
  - `test_out_of_order_observation_rejected`
  - `test_valid_until_overrides_stale_seconds`
  - `test_camera_moving_forces_unknown_posture`
  - `test_gyro_only_while_occupied_and_complete`
  - `test_pc_camera_absent_clears_synthetic_occupancy`
  - `test_unsupported_field_names_rejected`
  Use the same payloads as the matching `test_engine.py` tests.
- [ ] **Step 2: Run them** and expect them to fail.
- [ ] **Step 3: Implement `backend/core/sources.py`** and delegate the engine to it. `step()` sets `self.sensors = self.registry.snapshot(now, pc_camera=self.vision_source == "pc_camera")`.
- [ ] **Step 4: Run all checks.** The golden test must pass.
- [ ] **Step 5: Commit** `refactor: move source ingest and the sensor snapshot into SourceRegistry`.

### Task 5: `PresenceTracker`: chair over camera, held detection and occupancy

**Files:**
- Create: `backend/core/presence.py`.
- Modify: `backend/engine.py`. Move `_fuse_presence`, and the `present`, `occupancy` and `absent_since` bookkeeping in `step()`.
- Test: `tests/test_presence.py` (new).

**Interfaces:**
- Produces:
  - `Occupancy = Literal["EMPTY", "USER_PRESENT", "TEMPORARILY_AWAY"]`
  - `fuse_presence(sensors: SensorSnapshot, vision: SourceObservation | None, settings: Settings) -> bool`, with today's logic: chair occupancy wins, then one confident unambiguous camera person.
  - `class PresenceTracker`:
    - attributes `present: bool`, `occupancy: Occupancy`, `absent_since: float | None`
    - `update(now: float, present: bool, *, has_session: bool) -> None`
    - `absent_for(now: float) -> float`, which is 0.0 while present
    - `session_closed() -> None`, which sets `occupancy = "EMPTY"`
    - `reset() -> None`
- `FocusGuardEngine` keeps read-only properties `present` and `occupancy`. `state()["occupancy"]` is unchanged.

- [ ] **Step 1: Write the failing tests** in `tests/test_presence.py`:
  - `test_explicit_vacancy_vetoes_camera_person`: `occupied=0` with a confident camera person is not present.
  - `test_missing_chair_needs_confident_unambiguous_person`: with confidence below `confidence_min`, or with `ambiguous_people` set, the result is not present.
  - `test_absence_tracking`: `update(10, False, has_session=True)` gives `TEMPORARILY_AWAY` and `absent_for(25) == 15`. Then `update(30, True, ...)` gives `USER_PRESENT` and `absent_since is None`.
- [ ] **Step 2: Run them** and expect them to fail.
- [ ] **Step 3: Implement and delegate.**
- [ ] **Step 4: Run all checks.** The golden test must pass.
- [ ] **Step 5: Commit** `refactor: move presence fusion and occupancy into PresenceTracker`.

### Task 6: `RuleEngine` and typed rule durations

**Files:**
- Modify:
  - `backend/rules.py`: add `DurationSetting`, `rule_duration`, `Firing` and `RuleEngine`.
  - `backend/engine.py`: remove `_warn`, `condition_since`, `last_warning`, `rules` and `warning_counts`.
- Test:
  - `tests/test_rules.py`: extend it.
  - `tests/test_sinks.py`: rewrite `test_warn_flags_beep_only_when_rule_setting_and_session_allow` to inject a rule through the engine (see Interfaces) instead of calling `engine._warn`. Keep its four cases (a)–(d) and its assertions.

**Interfaces:**
- Produces, in `backend/rules.py`:
  - `DurationSetting = Literal["posture_warning_seconds", "noise_warning_seconds"]`, so `WarningRule.duration_setting` becomes `DurationSetting | None`.
  - `rule_duration(settings: Settings, name: DurationSetting | None) -> float`: an explicit `match` with no `getattr`; `None` gives `0.0`.
  - `@dataclass(frozen=True) class Firing: rule: WarningRule; beep: bool`
  - `class RuleEngine`:
    - `__init__(self, rules: Sequence[WarningRule] = WARNING_RULES)`
    - attributes `condition_since: dict[str, float]`, `last_warning: dict[str, float]`, `statuses: list[RuleStatus]`, `warning_counts: dict[str, int]`
    - `evaluate(ctx: RuleContext, now: float, *, has_session: bool) -> list[Firing]`:
      - rebuilds `statuses` in rule order;
      - skips `requires_session` rules when `has_session` is false;
      - applies today's debounce and cooldown;
      - `beep = rule.beeps and ctx.settings.buzzer_enabled and ctx.active`;
      - bumps `warning_counts`.
    - `clear_timers() -> None`, which clears `condition_since`
    - `reset() -> None`, which clears `condition_since` and `last_warning`
    - `reset_counts() -> None`
- `FocusGuardEngine.__init__(..., rules: Sequence[WarningRule] | None = None)` passes `rules` to `RuleEngine`. For each `Firing`, the engine:
  - calls `outputs.buzzer.pulse(now)` if `beep` is set;
  - emits `rule.key` with `rule.message`, `"warning"`, the `session_id` and `beep`;
  - bumps `rule.session_counter` on the session.
- `state()["rules"]` comes from `rule_engine.statuses`.

- [ ] **Step 1: Write the failing tests** in `tests/test_rules.py`:
  - `test_rule_duration_maps_each_setting`
  - `test_evaluate_debounces_then_respects_cooldown`: fires once after the duration, is silent during the cooldown, then fires again.
  - `test_requires_session_rules_skipped_without_session`
  - `test_clear_timers_keeps_cooldowns`
  Also remove the existing `# type: ignore[arg-type]` there by building a real `ScoreResult`.
- [ ] **Step 2: Run them** and expect them to fail.
- [ ] **Step 3: Implement and delegate,** then rewrite the `test_sinks` case to use `FocusGuardEngine(..., rules=(always_true_rule,))`.
- [ ] **Step 4: Run all checks.** The golden test must pass.
- [ ] **Step 5: Commit** `refactor: move warning evaluation into RuleEngine with typed durations`.

### Task 7: `SessionTracker` and the slim façade

**Files:**
- Create: `backend/core/session.py`.
- Modify: `backend/engine.py`.
  - Move `_recover_sessions`, `_start_session`, `_end_session`, `_persist_session`, `_account`, the state machine in `control()`, and the presence-driven pause/resume/end and break resets in `step()`.
  - `step()` becomes the ordered pipeline described below.
  - Mode and vision-source switches call each component's `reset()`.
- Test: `tests/test_session.py` (new), plus `tests/test_engine.py` (a new façade test).

**Interfaces:**
- Produces:
  - `SessionAction = Literal["start", "pause", "resume", "end", "break", "finish_break"]`
  - `class SessionTracker`:
    - `__init__(self, store: Store, emit: EventEmitter, settings: Callable[[], Settings])`
    - attributes `session: SessionRecord | None` and `auto_suppressed: bool`
    - `recover(now: float) -> None`, with `end_reason "backend_restart"`
    - `start(now: float, *, mode: Mode, vision_source: VisionSource, vision_input: VisionInput | None) -> None`
    - `end(now: float, reason: str = "user") -> SessionRecord`
    - `control(action: SessionAction, now: float) -> SessionRecord | None`: returns the ended session for `"end"`, and raises `ValueError` with today's messages otherwise
    - `account(dt: float, *, present: bool, sensors: SensorSnapshot, score: ScoreResult, noisy: bool) -> None`
    - `follow_presence(now: float, *, present: bool, absent_for: float) -> bool`: handles auto-resume after `away`, the pause at `occupancy_pause_seconds`, the end at `occupancy_end_minutes`, and the break reset at `break_duration_seconds`. Returns True when it ended the session.
    - `persist(now: float) -> None`
    - `count_sample() -> None`
    - `bump(counter: Literal["slouch_events"]) -> None`
    - property `active -> bool`, true when the state is ACTIVE
- `FocusGuardEngine` keeps a read-only property `session`. `FocusGuardEngine._end_session(now, reason)` is the only path that ends a session. It calls `sessions.end`, then `rule_engine.clear_timers()`, then `presence.session_closed()` when `reason == "absence_timeout"`, then updates the buzzer flag.
- `step(now, telemetry=None)` runs in this order, which is today's order:
  1. clock check
  2. `sessions.account`, with today's hardware/pc_camera/network_offline clamp
  3. `_simulate`, in demo only
  4. injected telemetry
  5. `registry.snapshot`
  6. `observation_valid_until = registry.valid_until(now)`
  7. `fuse_presence` → `presence.update`
  8. auto-start
  9. `sessions.follow_presence`
  10. VISION_OFFLINE / VISION_ONLINE edge
  11. `study_score.calculate`
  12. `rule_engine.evaluate` → firings
  13. buzzer flag
  14. sample → `outputs.record_sample` plus `sessions.count_sample`
  15. `sessions.persist`
  `study_score.calculate` is the Scorer; it gets no wrapper class.

- [ ] **Step 1: Write the failing tests:**
  - In `tests/test_session.py`:
    - `test_control_state_machine`, covering every illegal transition and its message;
    - `test_finish_break_restorative_only_after_break_duration`;
    - `test_follow_presence_pauses_then_ends`;
    - `test_recover_marks_open_sessions_backend_restart`.
  - In `tests/test_engine.py`:
    - `test_clock_regression_leaves_components_unchanged` (Review Focus 5): snapshot `state()` and `rules`, call `step(last_step - 1)`, assert the `ValueError`, then compare again.
    - `test_mode_switch_mid_session_resets_every_component` (Review Focus 2).
- [ ] **Step 2: Run them** and expect them to fail.
- [ ] **Step 3: Implement and slim the engine.** `backend/engine.py` should end at no more than about 350 lines.
- [ ] **Step 4: Run all checks.** The golden test must pass unchanged.
- [ ] **Step 5: Commit** `refactor: move session lifecycle into SessionTracker and slim the engine to a pipeline`.

### Task 8: Typed posture classifier records (replace `ClassifierRecord`)

**Files:**
- Modify:
  - `backend/vision/records.py`
  - `backend/vision/posture.py`, which has 22 uses
  - `backend/vision/head_bow.py`
  - `backend/vision/service.py`
  - `backend/vision/calibration.py`
- Test: the existing vision tests must pass unchanged. This task adds no behaviour.

**Interfaces:**
- Produces, in `records.py`. Enumerate the keys from the code. The camelCase keys in use include:
  - `personDetected`, `posture`, `confidence`, `geometry`, `subject`, `calibration`, `view`, `trackingMode`, `headBow`, `world`, `upperBody`;
  - geometry ratios such as `forwardRatio`, `neckDepthRatio`, `shoulderAngleDeg`, `torsoAngleDeg`, `headPitchRatio`;
  - calibration keys `baseline`, `frames`, `needed`, `collecting`, `schema`, `status`.
  The types are:
  - `PoseFrame(TypedDict, total=False)`: the classifier input frame
  - `Geometry(TypedDict, total=False)`: every value `float | None`, plus the two `*Source` strings
  - `CalibrationStatus(TypedDict)`
  - `Baseline(TypedDict, total=False)`
  - `CalibrationExport(TypedDict)`: `schema`, `view`, `baseline`
  - `PostureResult(TypedDict)`: the full `update()` return
- `ClassifierLike` uses these. `ClassifierRecord` is deleted.
- Where a value is truly dynamic (decoded calibration JSON), narrow it from `JsonObject` with `_narrow` helpers into the TypedDict.

- [ ] **Step 1: Delete the `ClassifierRecord` alias** and let pyright list every use, so the list is complete.
- [ ] **Step 2: Define the TypedDicts.**
  - Key names must match the existing JSON exactly. Calibration files on disk and the `/api/state` vision payload must stay byte-compatible.
  - Remove the file-level `# pyright: reportTypedDictNotRequiredAccess=false` from `posture.py`, `head_bow.py` and `subject.py` where guarded `.get()` reads make it unnecessary. Keep it only where you can name the guarded read in a comment.
- [ ] **Step 3: Run the vision tests unchanged, then all checks.** `uv run --project backend --locked python -m unittest tests.test_posture tests.test_posture_edges tests.test_head_bow tests.test_vision_service tests.test_vision_tracking tests.test_vision_subject -v`. Then run `grep -n "Any" backend/vision/*.py`. It may only find third-party boundaries (mediapipe, cv2, numpy), each with a reason comment.
- [ ] **Step 4: Commit** `refactor: type the posture classifier records`.

### Task 9: Smart Chair card shows why it is not connected

**Files:**
- Modify:
  - `backend/chair.py`
  - `frontend/src/lib/types.ts`
  - `frontend/src/pages/DevicesPage.tsx`
- Test:
  - `tests/test_chair.py`
  - `frontend/src/pages/DevicesPage.test.tsx`

**Interfaces:**
- `ClientLike` gains `@property error -> str | None`. `ChairClient` already has a public `error` attribute.
- `ChairStatus` gains `"unreachable"`.
- `CONNECT_TIMEOUT_S = 30.0`.
- `ChairAdapter`:
  - records `connecting_since`, set on `start()` and on a lost connection, cleared on connect;
  - `status` returns `"unreachable"` when it has been connecting for `>= CONNECT_TIMEOUT_S`;
  - `snapshot()` adds:
    - `"error": client.error or self.error`;
    - `"hint": str | None`;
    - `"connecting_since": float | None`.
  - `tick(now)` updates these; there is no `time.time()` in the status logic.
- Hint rule, computed in `from_env`:
  - when `CHAIR_MQTT_PLAINTEXT` is false and the port is 1883, the hint is `"Port 1883 is plain MQTT; set CHAIR_MQTT_PLAINTEXT=true for a loopback broker or use the TLS port 8883."`;
  - when it is true and the port is 8883, the hint is the mirror message;
  - log the hint once at WARNING.
  - Never put credentials in a hint or error.

- [ ] **Step 1: Write the failing tests:**
  - `test_status_becomes_unreachable_after_connect_timeout`: a fake client never connects; `tick(start+29)` gives `"connecting"`, and `tick(start+30)` gives `"unreachable"`.
  - `test_snapshot_carries_client_error_and_hint`
  - `test_tls_on_plain_port_gets_a_hint`, which uses env 1883 with plaintext false.
  - Frontend `test('chair card shows the hint and error when unreachable')`: the card's secondary line shows the hint, and the status reads "Unreachable".
- [ ] **Step 2: Run them** and expect them to fail.
- [ ] **Step 3: Implement.**
  - The Devices chair card shows the error or hint as an extra line when the status is not `connected`.
  - `ChairSnapshot` in `types.ts` gains the three fields.
- [ ] **Step 4: Run the backend and frontend checks.**
- [ ] **Step 5: Commit** `feat: show why the Smart Chair is not connected`.

### Task 10: Docs

**Files:**
- Modify:
  - `docs/ARCHITECTURE.md`: describe the components and the `step()` order.
  - `backend/API.md`: `hardware_camera`, `backend_restart`, the chair `error`/`hint`/`connecting_since`/`unreachable`, and the migration note.
  - `docs/HARDWARE.md`: the chair troubleshooting line for the plaintext hint.
  - `docs/superpowers/specs/2026-11-28-pi-hub-focusguard-integration-design.md` §7: mark P3 done, and record the user's API-rule override.
  - The workspace `../CLAUDE.md` (outside git, so don't commit it): replace mentions of `gateway` as a vision source, and add `backend/core/` to the architecture block.

- [ ] **Step 1: Make the edits.** Then run `grep -rn "\"gateway\"\|gateway_restart\|ClassifierRecord\|_warn(" backend docs tests README.md`. The only hits allowed are the migration and its tests, plus historical notes.
- [ ] **Step 2: Run the backend tests and pyright.**
- [ ] **Step 3: Commit** `docs: describe the split engine and the renamed vision source`.

---

## Decisions made in this plan (check these)

1. The new id is `hardware_camera` and the UI label is "Desk camera". It names the backend's own camera in hardware mode, which is Picamera2 on the Pi and OpenCV on the laptop profile.
2. The migration covers SQLite only, using `PRAGMA user_version` 0 → 1. Influx history keeps `gateway`, which is documented, not migrated.
3. The Scorer stays the `study_score.calculate` function with no class around it (YAGNI). The spec's "Scorer" box is that module.
4. Influx becomes an `OutputBus` sample listener, so `ChairAdapter` loses `on_point`.
5. The rename comes first and the golden test second, so the fixture already contains the final ids and stays fixed through the whole split.
6. `FocusGuardEngine` keeps read-only properties (`session`, `sources`, `present`, `occupancy`, `metrics`) and the `event`/`add_sink` delegates, because `main.py`, `chair.py`, `input_mode.py`, `hardware_runtime.py` and about 50 test lines use them. Private `_warn` is removed.
7. The chair's real TLS error isn't exposed by `chair-mqtt` 1.2.0 (no `on_connect_fail`). The card therefore shows `client.error` when it is set, a config hint and a 30 s `unreachable` status. A proper fix belongs in the `chair/` repo (release 1.3 exposing the connect failure); it is a follow-up and not part of this plan.
