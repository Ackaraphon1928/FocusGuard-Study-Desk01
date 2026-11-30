"""Explainable, deterministic decision engine. All time enters through ``now``.

No media, cloud client, network, or GPIO is used here. Hardware adapters publish
metadata; the same rules run in both simulator and hardware modes.
"""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
import math
import threading
from typing import TypedDict, Unpack

from pydantic import ValidationError

from ._narrow import json_object
from .core.outputs import EventContext, OutputBus, SampleListener, effective_vision_input
from .core.presence import Occupancy, PresenceTracker, fuse_presence
from .core.session import SessionTracker, is_session_action
from .core.sources import IngestAck as IngestAck, SourceRegistry, numeric as numeric
from .events import EventType
from .models import (
    ACCEL_AXES as ACCEL_AXES,
    ACCEL_FIELDS as ACCEL_FIELDS,
    ACTIVITY_SOURCE as ACTIVITY_SOURCE,
    AUDIO_SOURCE as AUDIO_SOURCE,
    CHAIR_MOVEMENT_SOURCE as CHAIR_MOVEMENT_SOURCE,
    CHAIR_SOURCE as CHAIR_SOURCE,
    ENVIRONMENT_SOURCE as ENVIRONMENT_SOURCE,
    GYRO_AXES as GYRO_AXES,
    SOURCES,
    VISION_SOURCE as VISION_SOURCE,
    DeviceStatus,
    EngineState,
    EventMetadata,
    EventRecord,
    HealthState,
    JsonObject,
    Mode,
    PrivacyState,
    SamplePoint,
    ScoreResult,
    SensorSnapshot,
    SessionRecord,
    Settings,
    SourceObservation,
    VisionInput,
    VisionSource,
    describe,
    iso as iso,
)
from .rules import WARNING_RULES, RuleContext, RuleEngine, WarningRule, break_interval_seconds, is_noisy
from .sinks import EventSink
from .storage import Store
from .study_score import calculate as study_score


# Every desk input enters the engine in-process: there are no desk MQTT topics
# and no HTTP telemetry route. Each source (see models.SOURCES) is fed through
# ingest_internal() (or step(telemetry=...) for the simulator and tests) and
# expires on its own.
#   vision          derived pose labels from the local camera (backend.vision)
#   pi_environment  Pi DHT11 temperature and humidity
#   pi_audio        Pi I2S microphone level in dBFS (uncalibrated, relative to
#                   digital full scale, so at most 0)
#   smartchair*     the Smart Chair, received only through chair_mqtt
#                   (backend.chair.ChairAdapter). Occupancy and movement are
#                   separate sources because they expire differently: occupancy
#                   is event-driven and stays valid between heartbeats, while
#                   movement exists only while the occupied chair is moving.
# The desk has no distance sensor. lux_estimate is estimated from the camera
# image; it is context for the dashboard and is never scored.

_NO_POSE = frozenset({"NO_PERSON", "UNKNOWN"})
_ON_PAPER = frozenset({"WRITING", "READING"})  # activity verdicts that explain a forward lean

SCENARIOS = {"normal", "slouch", "lean_forward", "lean_side", "movement", "noisy", "hot", "away", "camera_offline", "occluded", "network_offline"}
PC_CAMERA_SCENARIOS = {"normal", "movement", "noisy", "hot", "network_offline"}
PC_VISION_REQUIRED = {"person_detected", "posture", "confidence", "fps", "vision_available"}
PC_VISION_FIELDS = (SOURCES[VISION_SOURCE].fields - {"calibrating"})


class Metrics(TypedDict):
    telemetry_messages: int
    invalid_messages: int
    clock_regressions: int
    latencies_ms: list[float]
    warning_counts: dict[str, int]


class SessionEnded(TypedDict):
    session: SessionRecord


@dataclass(frozen=True)
class _PendingChairBatch:
    started_episode: bool
    duration_s: float
    gyro_rms: float | None
    accel_dyn_g: float | None


class FocusGuardEngine:
    def __init__(self, store: Store | None = None, mode: str = "demo", now: float = 0.0,
                 sinks: Sequence[EventSink] = (), rules: Sequence[WarningRule] | None = None) -> None:
        if mode not in ("demo", "hardware"):
            raise ValueError("Mode must be demo or hardware")
        self.store = store or Store()
        # Events, samples and the buzzer pulse leave the engine through one bus.
        self.outputs = OutputBus(self.store, self._event_context, sinks)
        self.lock = threading.RLock()
        # Unknown saved keys (settings for hardware the desk does not have) are
        # dropped, and a saved value that no longer validates reverts to its default.
        self.settings = Settings.load(self.store.settings())
        self.mode: Mode = mode
        # Camera selection is deliberately runtime-only. Restarting never turns
        # on a browser camera or resumes a previous person's observations.
        self.vision_source: VisionSource = "simulated" if mode == "demo" else "hardware_camera"
        self.vision_input: VisionInput = "python_backend"
        self.scenario = "normal"
        self.last_step = now
        self.last_sample: float | None = None
        self.observation_valid_until = now
        # Source ingest, freshness and the sensor snapshot; settings are read
        # through a callable because patch_settings replaces them.
        self.registry = SourceRegistry(lambda: self.settings)
        # The current session, its state machine, accounting and persistence.
        self.sessions = SessionTracker(self.store, self.outputs.emit, lambda: self.settings)
        # Presence fusion result, the occupancy label and the absence start.
        self.presence = PresenceTracker()
        # Warning debounce, cooldown, dashboard statuses and warning counts.
        self.rule_engine = RuleEngine(WARNING_RULES if rules is None else rules)
        self.actuators: dict[str, bool] = {"buzzer": False}
        self.sensors = self._empty_sensors()
        self.score = self._score()
        self._clock_regressions = 0
        self._ambiguous_people = False
        self._camera_moving = False
        self._imu_available = False
        self._chair_batch_driven = False
        self._pending_chair_batches: list[_PendingChairBatch] = []
        # An activity verdict captured at or before this moment predates the last presence or
        # posture break (the student left, or the camera lost them) and must not be kept.
        self._activity_floor: float | None = None
        self.sessions.recover(now)

    @property
    def session(self) -> SessionRecord | None:
        """The live session record (read-only attribute; callers may update its fields)."""
        return self.sessions.session

    @property
    def sources(self) -> Mapping[str, SourceObservation]:
        return self.registry.observations

    @property
    def present(self) -> bool:
        return self.presence.present

    @property
    def occupancy(self) -> Occupancy:
        return self.presence.occupancy

    @property
    def metrics(self) -> Metrics:
        source = self.registry.metrics
        return {"telemetry_messages": source["telemetry_messages"], "invalid_messages": source["invalid_messages"],
                "clock_regressions": self._clock_regressions, "latencies_ms": source["latencies_ms"],
                "warning_counts": self.rule_engine.warning_counts}

    def _score(self) -> ScoreResult:
        return study_score(self.sensors, self.settings.weights, self.settings.quiet_dbfs, present=self.present)

    @staticmethod
    def _empty_sensors() -> SensorSnapshot:
        return {
            "person_detected": None, "posture": "UNKNOWN", "confidence": None, "fps": None, "vision_available": False,
            "lux_estimate": None, "temperature_c": None, "humidity_percent": None, "noise_dbfs": None, "occupied": None,
            "gyro_x": None, "gyro_y": None, "gyro_z": None,
            "accel_x": None, "accel_y": None, "accel_z": None, "accel_dyn_g": None,
            "activity": None, "activity_confidence": None, "activity_tier": None,
            "activity_check_id": None, "phone_parked": None,
        }

    @property
    def buzzer_until(self) -> float:
        return self.outputs.buzzer.until

    def _event_context(self) -> EventContext:
        return EventContext(self.mode, self.vision_source, self.vision_input)

    def add_sink(self, sink: EventSink) -> None:
        with self.lock:
            self.outputs.add_sink(sink)

    def add_sample_listener(self, listener: SampleListener) -> None:
        """Receive each recorded sample point after it is stored, under the engine lock."""
        with self.lock:
            self.outputs.add_sample_listener(listener)

    def event(self, event_type: EventType, message: str, now: float, severity: str = "info",
              **metadata: Unpack[EventMetadata]) -> EventRecord:
        return self.outputs.emit(event_type, message, now, severity, **metadata)

    def emit_event(self, event_type: EventType, message: str, now: float, severity: str = "info",
                   **metadata: Unpack[EventMetadata]) -> EventRecord:
        """``event`` for callers outside the engine's own methods (worker threads): under the engine lock."""
        with self.lock:
            return self.event(event_type, message, now, severity, **metadata)

    def ingest_internal(self, source: str, payload: Mapping[str, object], now: float, *,
                        captured: float | None = None, valid_until: float | None = None) -> IngestAck:
        """Feed one desk source (vision, Pi sensors or the chair adapter) with its own expiry.

        ``captured`` is the observation time in epoch seconds (the Pi's receipt
        time for chair facts); ``valid_until`` replaces ``sensor_stale_seconds``
        for this observation, so event-driven chair occupancy does not expire
        between heartbeats.
        """
        with self.lock:
            if (source == ACTIVITY_SOURCE and captured is not None and self._activity_floor is not None
                    and captured <= self._activity_floor):
                return {"accepted": False, "source": source, "timestamp": iso(now)}
            return self.registry.ingest(source, payload, now, captured=captured, valid_until=valid_until)

    def _clear_activity(self, now: float) -> None:
        """Forget the activity verdict; one captured before ``now`` is not accepted later."""
        self.registry.clear(ACTIVITY_SOURCE)
        self._activity_floor = now
        self.sensors.update(activity=None, activity_confidence=None, activity_tier=None,
                            activity_check_id=None, phone_parked=None)

    def clear_internal(self, source: str) -> None:
        """Make a source unavailable now (for example, chair bridge offline)."""
        with self.lock:
            self.registry.clear(source)

    def record_chair_motion_batch(
        self,
        *,
        started_episode: bool,
        duration_s: float,
        gyro_rms: float | None,
        accel_dyn_g: float | None,
    ) -> None:
        """Queue one chair-classified motion batch to flush after session presence updates."""
        with self.lock:
            self._chair_batch_driven = True
            self._pending_chair_batches.append(
                _PendingChairBatch(
                    started_episode=started_episode,
                    duration_s=duration_s,
                    gyro_rms=gyro_rms,
                    accel_dyn_g=accel_dyn_g,
                )
            )

    def record_chair_movement_loss(self, dropped_batches: int, batch_s: float) -> None:
        """Forward lost chair movement batches to the active session accumulators."""
        with self.lock:
            self._chair_batch_driven = True
            if self.sessions.active and self.present:
                self.sessions.record_movement_loss(dropped_batches, batch_s)

    def patch_settings(self, changes: JsonObject, now: float) -> Settings:
        with self.lock:
            if not changes:
                raise ValueError("Provide a nonempty settings object")
            unknown = set(changes) - set(Settings.model_fields)
            if unknown:
                raise ValueError("Unknown settings: " + ", ".join(sorted(unknown)))
            try:
                merged = Settings.model_validate({**self.settings.model_dump(), **changes})
            except ValidationError as exc:
                raise ValueError(describe(exc)) from exc
            self.settings = merged
            self.store.save_settings(merged.model_dump())
            self.event(EventType.SETTINGS_UPDATED, "Desk preferences updated locally.", now, changed=list(changes))
            return merged

    def set_scenario(self, scenario: str, now: float) -> EngineState:
        with self.lock:
            if self.mode != "demo":
                raise ValueError("Demo scenarios require demo mode")
            if scenario not in SCENARIOS:
                raise ValueError("Unknown demo scenario")
            if self.vision_source == "pc_camera" and scenario not in PC_CAMERA_SCENARIOS:
                raise ValueError("This scenario simulates vision; choose Use simulated vision before selecting it")
            self.scenario = scenario
            self.rule_engine.clear_timers()
            self.event(EventType.DEMO_SCENARIO, f"Simulator scenario: {scenario.replace('_', ' ')}.", now, scenario=scenario)
            self.step(now)
            return self.state(now)

    def set_vision_source(self, source: str, now: float) -> EngineState:
        """Choose simulated pose or Python-computed camera metadata in demo mode."""
        with self.lock:
            if self.mode != "demo":
                raise ValueError("PC camera demo requires demo mode")
            if source not in ("simulated", "pc_camera"):
                raise ValueError("Vision source must be simulated or pc_camera")
            if source == self.vision_source:
                return self.state(now)
            # Keep a session's aggregate posture statistics within one source.
            # A source change also clears sustained-evidence timers and pulses.
            self.step(now)
            if self.session:
                self._end_session(now, "vision_source_changed")
            self.vision_source = source
            self.registry.clear(VISION_SOURCE)
            self.rule_engine.reset()
            self.outputs.buzzer.reset()
            self.presence.reset()
            self.sessions.auto_suppressed = False
            if source == "pc_camera" and self.scenario not in PC_CAMERA_SCENARIOS:
                self.scenario = "normal"
            self.last_sample = None
            self.event(EventType.VISION_SOURCE_CHANGED, f"Demo vision source: {source}.", now, vision_source=source)
            self.step(now)
            return self.state(now)

    def _effective_vision_input(self) -> VisionInput | None:
        return effective_vision_input(self.vision_source, self.vision_input)

    def set_vision_input(self, mode: str, now: float) -> EngineState:
        """Separate evidence and sessions when the physical camera input changes."""
        if mode not in ("python_backend", "pc_camera"):
            raise ValueError("Vision input must be python_backend or pc_camera")
        with self.lock:
            if self.mode != "demo" and mode == "pc_camera":
                raise ValueError("Browser PC camera requires demo mode")
            if self.vision_input == mode:
                return self.state(now)
            if self.vision_source == "pc_camera":
                self.step(now)
                if self.session:
                    self._end_session(now, "vision_input_changed")
                self.registry.clear(VISION_SOURCE)
                self.rule_engine.reset()
                self.outputs.buzzer.reset()
                self.presence.reset()
                self.sessions.auto_suppressed = False
                self.last_sample = None
            self.vision_input = mode
            self.event(EventType.VISION_INPUT_CHANGED, f"Python vision input: {mode}.", now,
                       vision_input=mode)
            self.step(now)
            return self.state(now)

    def ingest_pc_vision(self, payload: object, now: float) -> IngestAck:
        """Accept only derived labels, never a frame or landmark coordinates."""
        with self.lock:
            if self.mode != "demo" or self.vision_source != "pc_camera":
                raise ValueError("Select PC camera vision in demo mode before sending pose metadata")
            raw = json_object(payload)
            if raw is None or set(raw) - PC_VISION_FIELDS:
                raise ValueError("Only derived PC camera posture metadata is accepted")
            if not PC_VISION_REQUIRED.issubset(raw):
                raise ValueError("PC camera metadata requires person_detected, posture, confidence, fps and vision_available")
            return self.ingest_internal(VISION_SOURCE, raw, now)

    def set_mode(self, mode: str, now: float) -> EngineState:
        with self.lock:
            if mode not in ("demo", "hardware"):
                raise ValueError("Mode must be demo or hardware")
            if mode == self.mode:
                return self.state(now)
            if self.session:
                self._end_session(now, "mode_changed")
            self.mode = mode
            self.vision_source = "simulated" if mode == "demo" else "hardware_camera"
            self.vision_input = "python_backend"
            self.scenario = "normal"
            self.registry.clear_all()
            self._activity_floor = None
            self.rule_engine.reset()
            self.sensors = self._empty_sensors()
            self.presence.reset()
            self.sessions.auto_suppressed = False
            self.registry.reset_metrics()
            self._clock_regressions = 0
            self._ambiguous_people = False
            self._camera_moving = False
            self._imu_available = False
            self._chair_batch_driven = False
            self._pending_chair_batches.clear()
            self.rule_engine.reset_counts()
            self.outputs.buzzer.reset()
            self.actuators["buzzer"] = False
            self.event(EventType.MODE_CHANGED, f"Switched to {mode} mode.", now)
            self.step(now)
            return self.state(now)

    def _simulate(self, now: float) -> None:
        if self.scenario == "network_offline":
            return
        wave = math.sin(now / 7)
        source_data: dict[str, JsonObject] = {
            CHAIR_SOURCE: {"occupied": 1, "imu_available": True},
            CHAIR_MOVEMENT_SOURCE: {
                "gyro_x": round(abs(wave) * 1.2, 2),
                "gyro_y": round(abs(wave) * .7, 2),
                "gyro_z": .3,
                "accel_x": round(0.01 * abs(wave), 4),
                "accel_y": round(0.01 * abs(math.cos(now / 5)), 4),
                "accel_z": 0.01,
                "accel_dyn_g": 0.01,
            },
            ENVIRONMENT_SOURCE: {"temperature_c": round(25.4 + wave * .2, 1), "humidity_percent": round(53 + wave, 1)},
            AUDIO_SOURCE: {"noise_dbfs": round(-52 + wave * 2, 1)},
            VISION_SOURCE: {"person_detected": True, "posture": "GOOD", "confidence": .94, "fps": round(18.8 + wave * .4, 1),
                            "vision_available": True, "lux_estimate": 320.0},
        }
        if self.scenario == "slouch":
            source_data[VISION_SOURCE].update(posture="SLOUCH", confidence=.92)
        elif self.scenario == "lean_forward":
            source_data[VISION_SOURCE].update(posture="LEAN_FORWARD", confidence=.95)
        elif self.scenario == "lean_side":
            source_data[VISION_SOURCE].update(posture="LEAN_LEFT_RIGHT", confidence=.93)
        elif self.scenario == "movement":
            source_data[CHAIR_MOVEMENT_SOURCE].update(
                gyro_x=round(24 * abs(wave), 2),
                gyro_y=round(16 * abs(math.cos(now / 5)), 2),
                gyro_z=18,
                accel_x=round(0.25 * abs(wave), 4),
                accel_y=round(0.20 * abs(math.cos(now / 5)), 4),
                accel_z=0.18,
                accel_dyn_g=round(0.22 + 0.1 * abs(wave), 4),
            )
        elif self.scenario == "noisy":
            source_data[AUDIO_SOURCE]["noise_dbfs"] = round(-17 + wave * 2, 1)
        elif self.scenario == "hot":
            source_data[ENVIRONMENT_SOURCE].update(temperature_c=31.4, humidity_percent=72)
        elif self.scenario == "away":
            # The Smart Chair does not sample its IMU while vacant: no movement exists.
            source_data[CHAIR_SOURCE] = {"occupied": 0}
            del source_data[CHAIR_MOVEMENT_SOURCE]
            source_data[VISION_SOURCE].update(person_detected=False, posture="NO_PERSON", confidence=.96)
        elif self.scenario == "occluded":
            source_data[VISION_SOURCE].update(posture="UNKNOWN", confidence=.24)
        elif self.scenario == "camera_offline":
            source_data[VISION_SOURCE] = {"vision_available": False, "posture": "UNKNOWN", "person_detected": None, "confidence": 0, "fps": 0}
        if self.vision_source == "pc_camera":
            # Other desk measurements remain simulated.
            # Synthetic occupancy must follow the real camera instead of the
            # always-occupied simulator bypassing normal presence fusion.
            detected = self.registry.pc_camera_present(now)
            source_data.pop(VISION_SOURCE)
            source_data[CHAIR_SOURCE].update(occupied=1 if detected else None)
        for source, data in source_data.items():
            self.registry.ingest(source, data, now)

    def _start_session(self, now: float) -> None:
        self.sessions.start(
            now,
            mode=self.mode,
            vision_source=self.vision_source,
            vision_input=self._effective_vision_input(),
            last_present_epoch=now if self.present else None,
        )

    def _end_session(self, now: float, reason: str = "user") -> SessionRecord:
        """The only path that ends a session: save it, then clear what it owned."""
        self._pending_chair_batches.clear()
        ended = self.sessions.end(now, reason)
        self.rule_engine.clear_timers()
        if reason == "absence_timeout":
            self.presence.session_closed()
        self._actuate(now)
        return ended

    def control(self, action: str, now: float) -> EngineState | SessionEnded:
        with self.lock:
            if not is_session_action(action):
                raise ValueError("Unknown session action")
            self.step(now)
            if action == "start":
                self._start_session(now)
            elif action == "end":
                return {"session": self._end_session(now)}
            else:
                self.sessions.control(action, now)
            self.rule_engine.clear_timers()
            self.sessions.persist(now)
            self._actuate(now)
            return self.state(now)

    def _actuate(self, now: float) -> None:
        # The bounded warning buzzer is the only output; there is no lamp or fan.
        active = self.present and self.sessions.active
        self.actuators["buzzer"] = self.outputs.buzzer.on(now, enabled=self.settings.buzzer_enabled, active=active)

    def step(self, now: float, telemetry: Mapping[str, object] | None = None) -> SamplePoint | None:
        """Process one tick at UTC epoch seconds; safe to call with an injected clock.

        Pipeline: clock check, account the previous tick, simulate (demo),
        injected telemetry, snapshot and expiry, presence, auto-start, session
        follows presence, vision edge, score, rules, buzzer flag, sample, persist.
        """
        with self.lock:
            if now < self.last_step:
                self._clock_regressions += 1
                raise ValueError("Engine clock must not move backwards")
            settings = self.settings
            dt = now - self.last_step
            # Account only the previous observed state. Missing hardware does not
            # fabricate hours of successful sitting after a network outage.
            clamped = self.mode == "hardware" or self.vision_source == "pc_camera" or self.scenario == "network_offline"
            observed = min(dt, max(0, self.observation_valid_until - self.last_step)) if clamped else dt
            self.sessions.account(
                observed,
                present=self.present,
                sensors=self.sensors,
                score=self.score,
                noisy=is_noisy(self.sensors, settings),
                ambiguous_people=self._ambiguous_people,
                camera_moving=self._camera_moving,
                imu_available=self._imu_available,
                chair_batch_driven=self._chair_batch_driven,
            )
            if clamped and dt > settings.sensor_stale_seconds:
                self.rule_engine.clear_timers()
            self.last_step = now
            if self.mode == "demo":
                self._simulate(now)
            if telemetry:
                # Injected telemetry may name any source (simulator and tests);
                # adapters use ingest_internal().
                for source, payload in telemetry.items():
                    self.registry.ingest(source, payload, now)
            previous_vision = self.sensors["vision_available"]
            previous_posture = self.sensors["posture"]
            self.sensors = self.registry.snapshot(now, pc_camera=self.vision_source == "pc_camera")
            self.observation_valid_until = self.registry.valid_until(now)
            vision_obs = self.registry.vision()
            if vision_obs is not None and self.registry.fresh(vision_obs, now):
                self._ambiguous_people = bool(vision_obs.diagnostics.get("ambiguous_people"))
                self._camera_moving = bool(vision_obs.diagnostics.get("camera_moving"))
            else:
                self._ambiguous_people = False
                self._camera_moving = False
            chair_obs = self.registry.observations.get(CHAIR_SOURCE)
            if chair_obs is not None and self.registry.fresh(chair_obs, now):
                if "imu_available" in chair_obs.diagnostics:
                    self._imu_available = chair_obs.diagnostics["imu_available"] is True
                else:
                    movement_obs = self.registry.observations.get(CHAIR_MOVEMENT_SOURCE)
                    self._imu_available = movement_obs is not None and self.registry.fresh(movement_obs, now)
            else:
                self._imu_available = False
            prior_absent_for = self.presence.absent_for(now)
            was_present = self.present
            self.presence.update(now, fuse_presence(self.sensors, vision_obs, settings),
                                 has_session=self.session is not None)
            present = self.present
            # An activity verdict describes one person at the desk: it ends when presence changes or
            # the posture becomes NO_PERSON/UNKNOWN, and not on any other posture change.
            posture = self.sensors["posture"]
            if present != was_present or (posture in _NO_POSE and previous_posture not in _NO_POSE):
                self._clear_activity(now)
            if present and settings.auto_session and not self.session and not self.sessions.auto_suppressed:
                self._start_session(now)
            absent_for = prior_absent_for if present else self.presence.absent_for(now)
            if self.sessions.follow_presence(now, present=present, absent_for=absent_for):
                self._end_session(now, "absence_timeout")
            pending_batches = self._pending_chair_batches
            self._pending_chair_batches = []
            if self.sessions.active and present:
                for batch in pending_batches:
                    self.sessions.record_chair_motion_batch(
                        started_episode=batch.started_episode,
                        duration_s=batch.duration_s,
                        gyro_rms=batch.gyro_rms,
                        accel_dyn_g=batch.accel_dyn_g,
                    )
            if not present:
                self.sessions.auto_suppressed = False
            if previous_vision and not self.sensors["vision_available"]:
                self.event(EventType.VISION_OFFLINE, "Vision unavailable. Chair and environmental sensing continue.", now, "warning")
            elif not previous_vision and self.sensors["vision_available"]:
                self.event(EventType.VISION_ONLINE, "Local pose metadata is available.", now)
            self.score = self._score()
            active = self.sessions.active and present
            chair_motion_available = (
                self.sensors["occupied"] == 1
                and self._imu_available
                and not self.sessions.bout_movement_lost
            )
            ctx = RuleContext(
                self.sensors,
                self.session,
                settings,
                present,
                active,
                self.score,
                chair_motion_available=chair_motion_available,
                bout_motion_episodes=self.sessions.bout_motion_episodes,
                activity_fresh_on_paper=self.sensors["activity"] in _ON_PAPER,
            )
            for firing in self.rule_engine.evaluate(ctx, now, has_session=self.session is not None):
                rule = firing.rule
                if firing.beep:
                    self.outputs.buzzer.pulse(now)
                self.event(rule.key, rule.format_message(ctx), now, "warning",
                           session_id=self.session["id"] if self.session else None, beep=firing.beep)
                if rule.session_counter is not None:
                    self.sessions.bump(rule.session_counter)
            self._actuate(now)
            point: SamplePoint | None = None
            if self.last_sample is None or now - self.last_sample >= 1:
                self.last_sample = now
                point = self._sample_point(now, active)
                self.outputs.record_sample(now, self.session["id"] if self.session else None, point)
                self.sessions.count_sample()
            self.sessions.persist(now)
            return point

    def _sample_point(self, now: float, active: bool) -> SamplePoint:
        sensors = self.sensors
        return {
            "timestamp": iso(now), "mode": self.mode, "vision_source": self.vision_source,
            "vision_input": self._effective_vision_input(),
            "score": self.score["total"], "score_version": self.score["version"],
            "score_coverage_percent": self.score["coverage_percent"],
            "occupied": self.present, "occupancy_input": sensors["occupied"],
            "vision_confidence": sensors["confidence"],
            "noise_dbfs": sensors["noise_dbfs"], "temperature_c": sensors["temperature_c"],
            "humidity_percent": sensors["humidity_percent"], "lux_estimate": sensors["lux_estimate"],
            "gyro_x": sensors["gyro_x"], "gyro_y": sensors["gyro_y"], "gyro_z": sensors["gyro_z"],
            "accel_x": sensors["accel_x"], "accel_y": sensors["accel_y"], "accel_z": sensors["accel_z"],
            "accel_dyn_g": sensors["accel_dyn_g"],
            "posture": sensors["posture"], "person_detected": sensors["person_detected"],
            "vision_available": sensors["vision_available"], "fps": sensors["fps"],
            "buzzer": self.actuators["buzzer"],
            "session_active": active,
            "session_seconds": round(self.session["elapsed_seconds"], 2) if self.session else 0.0,
        }

    def state(self, now: float) -> EngineState:
        with self.lock:
            settings = self.settings
            devices: list[DeviceStatus] = []
            for source_id, spec in SOURCES.items():
                if source_id == CHAIR_MOVEMENT_SOURCE:
                    continue  # Same physical chair; its status follows occupancy below.
                if source_id == ACTIVITY_SOURCE:
                    continue  # A ParentSense verdict, not a device.
                observation = self.registry.observations.get(source_id)
                is_vision = spec.device_id == "vision"
                available = self.registry.fresh(observation, now) and (not is_vision or bool(self.sensors["vision_available"]))
                name = spec.name
                if is_vision and self.vision_source == "pc_camera":
                    name = "PC browser camera · Python MediaPipe" if self.vision_input == "pc_camera" else "Backend camera · Python MediaPipe"
                device: DeviceStatus = {
                    "id": spec.device_id, "name": name, "status": "online" if available else "offline",
                    "last_seen": iso(observation.seen) if observation else None,
                    "simulated": self.mode == "demo" and (not is_vision or self.vision_source == "simulated")}
                if is_vision:
                    device["source"] = self.vision_source
                devices.append(device)
            session = deepcopy(self.session)
            if session:
                session["wall_seconds"] = max(0, now - session["started_epoch"])
                session["break_remaining_seconds"] = max(0, settings.break_duration_seconds - (now - session.get("break_started", now))) if session["state"] == "BREAK" else 0
                effective = break_interval_seconds(settings, self.score)
                session["break_due_in_seconds"] = max(0, effective - session["continuous_sitting_seconds"])
                session["break_interval_effective_seconds"] = effective
                session["eye_break_due_in_seconds"] = max(0, settings.eye_break_interval_minutes * 60 - session["screen_seconds"])
            vision = self.registry.vision()
            pc_input = self.vision_source == "pc_camera" and self.vision_input == "pc_camera"
            privacy: PrivacyState = {
                "video_upload": pc_input, "camera_frame_transport": "browser_to_python" if pc_input else "backend_local",
                "cloud_video_upload": False, "audio_recording": False, "cloud_ai_consent": settings.cloud_ai_consent,
                "stored_data": "Derived sensor metadata and aggregate session statistics only"}
            health: HealthState = {
                "mqtt": "demo" if self.mode == "demo" else "not_configured", "influxdb": "not_configured",
                "ai": "consent_required" if not settings.cloud_ai_consent else "not_configured",
                "storage": "local_sqlite", "vision": "online" if self.sensors["vision_available"] else "offline"}
            events: list[EventRecord | JsonObject] = list(self.store.events(30, mode=self.mode))
            return {
                "mode": self.mode, "vision_source": self.vision_source, "vision_input": self._effective_vision_input(),
                "vision_last_seen": iso(vision.seen) if vision else None, "now": iso(now),
                "running": bool(session and session["state"] == "ACTIVE"), "scenario": self.scenario,
                "occupancy": self.occupancy, "sensors": deepcopy(self.sensors), "score": deepcopy(self.score),
                "session": session, "actuators": deepcopy(self.actuators), "devices": devices,
                "events": events, "settings": settings.model_dump(),
                "rules": deepcopy(self.rule_engine.statuses), "privacy": privacy, "health": health}

    def session_aggregates(self, session: SessionRecord) -> dict[str, float | int | None]:
        # Deliberate allowlist is the entire cloud boundary. No samples, event
        # timeline, frame, audio, identifiers, or occupancy history are included.
        return {"session_minutes": round(session.get("elapsed_seconds", 0) / 60, 1), "study_condition_score": session.get("average_score"), "good_posture_percent": session.get("good_posture_percent"), "slouch_events": session.get("slouch_events", 0), "breaks": session.get("breaks", 0), "noise_warning_minutes": round(session.get("noise_warning_seconds", 0) / 60, 1), "average_temperature": session.get("average_temperature")}

    def observed_metrics(self) -> JsonObject:
        with self.lock:
            latencies = sorted(self.metrics["latencies_ms"])
            return {"telemetry_messages": self.metrics["telemetry_messages"], "invalid_messages": self.metrics["invalid_messages"], "observed_fps": self.sensors["fps"], "vision_source": self.vision_source, "vision_input": self._effective_vision_input(), "vision_confidence": self.sensors["confidence"], "ingestion_latency_ms": {"mean": round(sum(latencies) / len(latencies), 2) if latencies else None, "p95": round(latencies[max(0, math.ceil(.95 * len(latencies)) - 1)], 2) if latencies else None, "samples": len(latencies), "note": "Measured only for sources that send an ISO timestamp (in-process sources send none); synchronized clocks required. Simulator has no measured hardware latency."}, "warning_counts": deepcopy(self.metrics["warning_counts"]), "posture_accuracy": None, "note": ("PC camera FPS is measured by the Python backend; environment and chair remain simulated. " if self.vision_source == "pc_camera" else "") + "Accuracy and MAE require labeled ground truth; no benchmark values are fabricated.", "mode": self.mode}
