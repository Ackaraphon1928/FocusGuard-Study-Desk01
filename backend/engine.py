"""Explainable, deterministic decision engine. All time enters through ``now``.

No media, cloud client, network, or GPIO is used here. Hardware adapters publish
metadata; the same rules run in both simulator and hardware modes.
"""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime, timezone
import math
import logging
import threading
from typing import Literal, TypedDict, Unpack
import uuid

from pydantic import ValidationError

from ._narrow import json_object
from .events import EventType
from .models import (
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
    PostureLabel,
    PrivacyState,
    RuleStatus,
    SamplePoint,
    Scalar,
    ScoreResult,
    SensorSnapshot,
    SessionRecord,
    Settings,
    SourceObservation,
    describe,
)
from .rules import WARNING_RULES, RuleContext, WarningRule, break_interval_seconds, is_noisy
from .sinks import EventSink
from .storage import Store
from .study_score import POSTURE_POINTS, VERSION as SCORE_VERSION, calculate as study_score


GYRO_FIELDS = frozenset(GYRO_AXES)
POSTURE_LABELS: tuple[PostureLabel, ...] = ("GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT", "NO_PERSON", "UNKNOWN")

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


class IngestAck(TypedDict):
    accepted: bool
    source: str
    timestamp: str


class SessionEnded(TypedDict):
    session: SessionRecord


def iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def numeric(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _float(data: Mapping[str, Scalar], key: str) -> float | None:
    value = data.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _flag(data: Mapping[str, Scalar], key: str) -> bool | None:
    value = data.get(key)
    return value if isinstance(value, bool) else None


def _posture(data: Mapping[str, Scalar]) -> PostureLabel:
    value = data.get("posture")
    for label in POSTURE_LABELS:
        if value == label:
            return label
    return "UNKNOWN"


def _occupied(data: Mapping[str, Scalar]) -> Literal[0, 1] | None:
    value = data.get("occupied")
    if isinstance(value, bool):
        return None
    return 1 if value == 1 else 0 if value == 0 else None


def _new_metrics() -> Metrics:
    return {"telemetry_messages": 0, "invalid_messages": 0, "clock_regressions": 0, "latencies_ms": [], "warning_counts": {}}


class FocusGuardEngine:
    def __init__(self, store: Store | None = None, mode: str = "demo", now: float = 0.0,
                 sinks: Sequence[EventSink] = ()) -> None:
        if mode not in {"demo", "hardware"}:
            raise ValueError("Mode must be demo or hardware")
        self.store = store or Store()
        self.sinks: list[EventSink] = list(sinks)
        self.lock = threading.RLock()
        # Unknown saved keys (settings for hardware the desk does not have) are
        # dropped, and a saved value that no longer validates reverts to its default.
        self.settings = Settings.load(self.store.settings())
        self.mode = mode
        # Camera selection is deliberately runtime-only. Restarting never turns
        # on a browser camera or resumes a previous person's observations.
        # "gateway" is a legacy persisted id for the in-process backend camera; rename with a data migration in P3.
        self.vision_source = "simulated" if mode == "demo" else "gateway"
        self.vision_input: str = "python_backend"
        self.scenario = "normal"
        self.last_step = now
        self.last_sample: float | None = None
        self.observation_valid_until = now
        self.sources: dict[str, SourceObservation] = {}
        self.session: SessionRecord | None = None
        self.auto_suppressed = False
        self.occupancy = "EMPTY"
        self.present = False
        self.absent_since: float | None = None
        self.condition_since: dict[str, float] = {}
        self.last_warning: dict[str, float] = {}
        self.rules: list[RuleStatus] = []
        self.buzzer_until = 0.0
        self.actuators: dict[str, bool] = {"buzzer": False}
        self.sensors = self._empty_sensors()
        self.score = self._score()
        self.metrics = _new_metrics()
        self.last_error: str | None = None
        self._recover_sessions(now)

    def _score(self) -> ScoreResult:
        return study_score(self.sensors, self.settings.weights, self.settings.quiet_dbfs)

    def _recover_sessions(self, now: float) -> None:
        # A process restart cannot reconstruct an uninterrupted sitting interval.
        for old in self.store.sessions():
            if old.get("state") in {"ACTIVE", "PAUSED", "BREAK"}:
                old["state"] = "ENDED"
                old["ended_at"] = iso(now)
                old["end_reason"] = "gateway_restart"
                self.store.save_session(old, now)

    @staticmethod
    def _empty_sensors() -> SensorSnapshot:
        return {
            "person_detected": None, "posture": "UNKNOWN", "confidence": None, "fps": None, "vision_available": False,
            "lux_estimate": None, "temperature_c": None, "humidity_percent": None, "noise_dbfs": None, "occupied": None,
            "gyro_x": None, "gyro_y": None, "gyro_z": None,
        }

    def add_sink(self, sink: EventSink) -> None:
        with self.lock:
            self.sinks.append(sink)

    def event(self, event_type: EventType, message: str, now: float, severity: str = "info",
              **metadata: Unpack[EventMetadata]) -> EventRecord:
        vision_source = metadata.get("vision_source", self.vision_source)
        if vision_source not in {"simulated", "pc_camera", "gateway"}:
            raise ValueError("Invalid event vision source")
        vision_input = metadata["vision_input"] if "vision_input" in metadata else self._effective_vision_input(vision_source)
        if vision_input not in {None, "python_backend", "pc_camera"}:
            raise ValueError("Invalid event vision input")
        data: EventRecord = {"id": uuid.uuid4().hex, "event_type": event_type, "severity": severity, "message": message,
                             "timestamp": iso(now), "mode": metadata.get("mode", self.mode),
                             "vision_source": vision_source, "vision_input": vision_input}
        if "session_id" in metadata:
            data["session_id"] = metadata["session_id"]
        if "scenario" in metadata:
            data["scenario"] = metadata["scenario"]
        if "changed" in metadata:
            data["changed"] = metadata["changed"]
        if "restorative" in metadata:
            data["restorative"] = metadata["restorative"]
        if "source" in metadata:
            data["source"] = metadata["source"]
        if "beep" in metadata:
            data["beep"] = metadata["beep"]
        self.store.save_event(data, now)
        logger = logging.getLogger("focusguard.engine")
        for sink in self.sinks:
            try:
                sink.handle(data)
            except Exception as exc:
                detail = " ".join(f"{type(exc).__name__}: {exc}".split())
                logger.warning("event sink failed sink=%s error=%s", type(sink).__name__, detail)
        logger.log(logging.WARNING if severity in {"warning", "critical"} else logging.INFO,
                   "event=%s mode=%s vision=%s input=%s session=%s message=%s", event_type, self.mode,
                   vision_source, vision_input or "-", metadata.get("session_id", "-"), message)
        return data

    def ingest_internal(self, source: str, payload: Mapping[str, object], now: float, *,
                        captured: float | None = None, valid_until: float | None = None) -> IngestAck:
        """Feed one desk source (vision, Pi sensors or the chair adapter) with its own expiry.

        ``captured`` is the observation time in epoch seconds (the Pi's receipt
        time for chair facts); ``valid_until`` replaces ``sensor_stale_seconds``
        for this observation, so event-driven chair occupancy does not expire
        between heartbeats.
        """
        return self._ingest_checked(source, payload, now, captured=captured, valid_until=valid_until)

    def clear_internal(self, source: str) -> None:
        """Make a source unavailable now (for example, chair bridge offline)."""
        if source not in SOURCES:
            raise ValueError("Unknown source")
        with self.lock:
            self.sources.pop(source, None)

    def _ingest_checked(self, source: str, payload: object, now: float, captured: float | None = None,
                        valid_until: float | None = None) -> IngestAck:
        with self.lock:
            try:
                if source not in SOURCES:
                    raise ValueError("Unknown telemetry source")
                return self._ingest(source, payload, now, captured, valid_until)
            except (ValueError, TypeError) as exc:
                self.metrics["invalid_messages"] += 1
                self.last_error = str(exc)
                raise ValueError(str(exc)) from exc

    def _expiry(self, source: SourceObservation) -> float:
        if source.valid_until is not None:
            return source.valid_until
        return min(source.captured, source.seen) + self.settings.sensor_stale_seconds

    def _fresh(self, source: SourceObservation | None, now: float) -> bool:
        return source is not None and now <= self._expiry(source)

    def _ingest(self, source: str, payload: object, now: float, captured_at: float | None = None,
                valid_until: float | None = None) -> IngestAck:
        raw = json_object(payload)
        if raw is None:
            raise ValueError("Telemetry must be a JSON object")
        spec = SOURCES[source]
        unexpected = set(raw) - set(spec.payload.model_fields)
        if unexpected:
            raise ValueError("Only derived sensor metadata is accepted; unsupported fields: " + ", ".join(sorted(unexpected)))
        stamp = raw.get("timestamp")
        if stamp is not None and not isinstance(stamp, str):
            raise ValueError("timestamp must be an ISO 8601 string with a timezone")
        try:
            parsed = spec.payload.model_validate(raw)
        except ValidationError as exc:
            raise ValueError(describe(exc)) from exc
        # Only the fields the sender named are kept; an explicit null stays null.
        values: dict[str, Scalar] = {key: value for key, value in parsed.model_dump(exclude_unset=True).items() if key in spec.fields}
        if not values:
            raise ValueError("Telemetry contains no sensor metadata")
        captured = now
        if captured_at is not None:
            if not numeric(captured_at) or captured_at > now + 30:
                raise ValueError("Internal observation time must be finite and not in the future")
            captured = float(captured_at)
        if valid_until is not None and not numeric(valid_until):
            raise ValueError("valid_until must be finite")
        if stamp is not None:
            try:
                moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if moment.tzinfo is None:
                    raise ValueError()
                captured = moment.timestamp()
            except (ValueError, TypeError):
                raise ValueError("timestamp must be an ISO 8601 string with a timezone")
            if captured > now + 30:
                raise ValueError("Telemetry timestamp is too far in the future")
            self.metrics["latencies_ms"].append(max(0.0, (now - captured) * 1000))
            self.metrics["latencies_ms"] = self.metrics["latencies_ms"][-1000:]
        previous = self.sources.get(source)
        if previous and captured < previous.captured:
            raise ValueError("Out-of-order telemetry rejected")
        # Payloads are snapshots. Omitted fields become unknown instead of leaving
        # an old numeric reading artificially fresh after a sensor fails.
        sensor_data = {key: value for key, value in values.items() if key in spec.sensor_fields}
        if not sensor_data:
            raise ValueError("Telemetry contains no sensor metadata")
        self.sources[source] = SourceObservation(
            data=sensor_data, seen=now, captured=captured, valid_until=valid_until,
            diagnostics={key: value for key, value in values.items() if key in spec.diagnostic_fields})
        self.metrics["telemetry_messages"] += 1
        return {"accepted": True, "source": source, "timestamp": iso(now)}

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
            self.condition_since.clear()
            self.event(EventType.DEMO_SCENARIO, f"Simulator scenario: {scenario.replace('_', ' ')}.", now, scenario=scenario)
            self.step(now)
            return self.state(now)

    def set_vision_source(self, source: str, now: float) -> EngineState:
        """Choose simulated pose or Python-computed camera metadata in demo mode."""
        with self.lock:
            if self.mode != "demo":
                raise ValueError("PC camera demo requires demo mode")
            if source not in {"simulated", "pc_camera"}:
                raise ValueError("Vision source must be simulated or pc_camera")
            if source == self.vision_source:
                return self.state(now)
            # Keep a session's aggregate posture statistics within one source.
            # A source change also clears sustained-evidence timers and pulses.
            self.step(now)
            if self.session:
                self._end_session(now, "vision_source_changed")
            self.vision_source = source
            self.sources.pop(VISION_SOURCE, None)
            self.condition_since.clear()
            self.last_warning.clear()
            self.buzzer_until = 0.0
            self.present = False
            self.occupancy = "EMPTY"
            self.absent_since = None
            self.auto_suppressed = False
            if source == "pc_camera" and self.scenario not in PC_CAMERA_SCENARIOS:
                self.scenario = "normal"
            self.last_sample = None
            self.event(EventType.VISION_SOURCE_CHANGED, f"Demo vision source: {source}.", now, vision_source=source)
            self.step(now)
            return self.state(now)

    def _effective_vision_input(self, source: str | None = None) -> str | None:
        source = self.vision_source if source is None else source
        if source == "pc_camera":
            return self.vision_input
        return "python_backend" if source == "gateway" else None

    def set_vision_input(self, mode: str, now: float) -> EngineState:
        """Separate evidence and sessions when the physical camera input changes."""
        if mode not in {"python_backend", "pc_camera"}:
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
                self.sources.pop(VISION_SOURCE, None)
                self.condition_since.clear()
                self.last_warning.clear()
                self.buzzer_until = 0.0
                self.present = False
                self.occupancy = "EMPTY"
                self.absent_since = None
                self.auto_suppressed = False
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

    def _pc_camera_present(self, now: float) -> bool:
        source = self.sources.get(VISION_SOURCE)
        if not source:
            return False
        stale = self.settings.sensor_stale_seconds
        data = source.data
        return (now - source.seen <= stale and now - source.captured <= stale
                and data.get("vision_available") is True and data.get("person_detected") is True
                and (_float(data, "confidence") or 0) >= self.settings.confidence_min
                and not source.diagnostics.get("ambiguous_people"))

    def set_mode(self, mode: str, now: float) -> EngineState:
        with self.lock:
            if mode not in {"demo", "hardware"}:
                raise ValueError("Mode must be demo or hardware")
            if mode == self.mode:
                return self.state(now)
            if self.session:
                self._end_session(now, "mode_changed")
            self.mode = mode
            self.vision_source = "simulated" if mode == "demo" else "gateway"
            self.vision_input = "python_backend"
            self.scenario = "normal"
            self.sources.clear()
            self.condition_since.clear()
            self.last_warning.clear()
            self.sensors = self._empty_sensors()
            self.present = False
            self.occupancy = "EMPTY"
            self.absent_since = None
            self.auto_suppressed = False
            self.metrics = _new_metrics()
            self.actuators["buzzer"] = False
            self.event(EventType.MODE_CHANGED, f"Switched to {mode} mode.", now)
            self.step(now)
            return self.state(now)

    def _simulate(self, now: float) -> None:
        if self.scenario == "network_offline":
            return
        wave = math.sin(now / 7)
        source_data: dict[str, JsonObject] = {
            CHAIR_SOURCE: {"occupied": 1},
            CHAIR_MOVEMENT_SOURCE: {"gyro_x": round(abs(wave) * 1.2, 2), "gyro_y": round(abs(wave) * .7, 2), "gyro_z": .3},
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
            source_data[CHAIR_MOVEMENT_SOURCE].update(gyro_x=round(24 * abs(wave), 2), gyro_y=round(16 * abs(math.cos(now / 5)), 2), gyro_z=18)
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
            detected = self._pc_camera_present(now)
            source_data.pop(VISION_SOURCE)
            source_data[CHAIR_SOURCE].update(occupied=1 if detected else None)
        for source, data in source_data.items():
            self._ingest_checked(source, data, now)

    def _refresh_sensors(self, now: float) -> None:
        fresh = {name: source.data for name, source in self.sources.items() if self._fresh(source, now)}
        merged: dict[str, Scalar] = {"posture": "UNKNOWN", "vision_available": False}
        for data in fresh.values():
            merged.update({key: value for key, value in data.items() if key not in GYRO_FIELDS})
        if VISION_SOURCE in fresh and "vision_available" not in fresh[VISION_SOURCE]:
            merged["vision_available"] = True
        sensors: SensorSnapshot = {
            "person_detected": _flag(merged, "person_detected"), "posture": _posture(merged),
            "confidence": _float(merged, "confidence"), "fps": _float(merged, "fps"),
            "vision_available": _flag(merged, "vision_available"), "lux_estimate": _float(merged, "lux_estimate"),
            "temperature_c": _float(merged, "temperature_c"), "humidity_percent": _float(merged, "humidity_percent"),
            "noise_dbfs": _float(merged, "noise_dbfs"), "occupied": _occupied(merged),
            "gyro_x": None, "gyro_y": None, "gyro_z": None,
        }
        # Movement is context only while the chair reports itself occupied; a
        # partial triad is unavailable rather than padded with zeros.
        movement = fresh.get(CHAIR_MOVEMENT_SOURCE, {})
        gyro_x, gyro_y, gyro_z = (_float(movement, axis) for axis in GYRO_AXES)
        if sensors["occupied"] == 1 and gyro_x is not None and gyro_y is not None and gyro_z is not None:
            sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"] = gyro_x, gyro_y, gyro_z
        if not sensors["vision_available"]:
            sensors["posture"] = "UNKNOWN"
            sensors["person_detected"] = None
            sensors["confidence"] = None
            sensors["fps"] = None
            sensors["lux_estimate"] = None
        elif sensors["posture"] != "UNKNOWN":
            no_person = sensors["posture"] == "NO_PERSON" and sensors["person_detected"] is False
            reliable_pose = (sensors["posture"] in POSTURE_POINTS and sensors["person_detected"] is True
                             and (sensors["confidence"] or 0) >= self.settings.confidence_min)
            if not (no_person or reliable_pose):
                sensors["posture"] = "UNKNOWN"
        vision = self.sources.get(VISION_SOURCE)
        diagnostics = vision.diagnostics if vision else {}
        if diagnostics.get("ambiguous_people") or diagnostics.get("camera_moving"):
            # A moving camera (pan tracking) or several people cannot give a
            # trustworthy pose.
            sensors["posture"] = "UNKNOWN"
        if self.vision_source == "pc_camera" and not self._pc_camera_present(now):
            # Also applies when the environmental simulator is paused by the
            # network-offline scenario. Old synthetic votes cannot outlive pose.
            sensors["occupied"] = 0 if sensors["posture"] == "NO_PERSON" else None
        self.sensors = sensors

    def _noisy(self) -> bool:
        return is_noisy(self.sensors, self.settings)

    def _fuse_presence(self) -> bool:
        s = self.sensors
        if s["occupied"] is not None:
            return s["occupied"] == 1
        # Without chair occupancy, presence rests on one confident, fresh camera
        # person (there is no PIR). Stale vision is already cleared above, and a
        # frame with several people cannot tell whose desk it is.
        vision = self.sources.get(VISION_SOURCE)
        if vision and vision.diagnostics.get("ambiguous_people"):
            return False
        return s["person_detected"] is True and (s["confidence"] or 0) >= self.settings.confidence_min

    def _start_session(self, now: float) -> None:
        self.session = {
            "id": uuid.uuid4().hex[:12], "started_at": iso(now), "started_epoch": now, "state": "ACTIVE", "mode": self.mode,
            "vision_source": self.vision_source, "vision_input": self._effective_vision_input(),
            "elapsed_seconds": 0.0, "sitting_seconds": 0.0, "continuous_sitting_seconds": 0.0, "screen_seconds": 0.0,
            "breaks": 0, "good_posture_seconds": 0.0, "observed_posture_seconds": 0.0, "score_integral": 0.0,
            "score_seconds": 0.0, "good_posture_percent": None, "average_score": None, "slouch_events": 0,
            "noise_warning_seconds": 0.0, "temperature_integral": 0.0, "temperature_seconds": 0.0, "summary": None,
            "pause_reason": None, "sample_count": 0, "score_version": SCORE_VERSION, "score_coverage_integral": 0.0,
            "average_score_coverage_percent": None,
        }
        self.auto_suppressed = False
        self.event(EventType.SESSION_STARTED, "Study session started.", now)

    def _end_session(self, now: float, reason: str = "user") -> SessionRecord:
        if not self.session:
            raise ValueError("No current session")
        self.session["state"] = "ENDED"
        self.session["ended_at"] = iso(now)
        self.session["end_reason"] = reason
        self._persist_session(now)
        ended = deepcopy(self.session)
        self.session = None
        self.condition_since.clear()
        self.auto_suppressed = True
        self._actuate(now)
        self.event(EventType.SESSION_ENDED, "Session saved. Your aggregate summary is ready.", now, session_id=ended["id"])
        return ended

    def _persist_session(self, now: float) -> None:
        if not self.session:
            return
        s = self.session
        s["duration_seconds"] = round(s["elapsed_seconds"], 1)
        s["wall_seconds"] = max(0, now - s["started_epoch"])
        s["good_posture_percent"] = round(s["good_posture_seconds"] / s["observed_posture_seconds"] * 100, 1) if s["observed_posture_seconds"] else None
        s["average_score"] = round(s["score_integral"] / s["score_seconds"], 1) if s["score_seconds"] else None
        s["average_score_coverage_percent"] = (
            round(s["score_coverage_integral"] / s["score_seconds"], 1) if s["score_seconds"] else None)
        s["average_temperature"] = round(s["temperature_integral"] / s["temperature_seconds"], 1) if s["temperature_seconds"] else None
        self.store.save_session(deepcopy(s), s["started_epoch"])

    def _account(self, dt: float) -> None:
        if not self.session:
            return
        s = self.session
        if s["state"] == "ACTIVE" and self.present:
            s["elapsed_seconds"] += dt
            s["sitting_seconds"] += dt
            s["continuous_sitting_seconds"] += dt
            s["screen_seconds"] += dt
            if self.score["total"] is not None:
                s["score_integral"] += self.score["total"] * dt
                s["score_coverage_integral"] += self.score["coverage_percent"] * dt
                s["score_seconds"] += dt
            if self.sensors["posture"] in POSTURE_POINTS:
                s["observed_posture_seconds"] += dt
                if self.sensors["posture"] == "GOOD":
                    s["good_posture_seconds"] += dt
            if self._noisy():
                s["noise_warning_seconds"] += dt
            temperature = self.sensors["temperature_c"]
            if temperature is not None:
                s["temperature_integral"] += temperature * dt
                s["temperature_seconds"] += dt

    def control(self, action: str, now: float) -> EngineState | SessionEnded:
        with self.lock:
            if action not in {"start", "pause", "resume", "end", "break", "finish_break"}:
                raise ValueError("Unknown session action")
            self.step(now)
            if action == "start":
                if self.session:
                    raise ValueError("A session already exists")
                self._start_session(now)
            elif action == "end":
                return {"session": self._end_session(now)}
            elif not self.session:
                raise ValueError("No current session")
            elif action == "pause":
                if self.session["state"] != "ACTIVE":
                    raise ValueError("Only an active session can be paused")
                self.session["state"] = "PAUSED"
                self.session["pause_reason"] = "manual"
                self.event(EventType.SESSION_PAUSED, "Session paused.", now)
            elif action == "resume":
                if self.session["state"] != "PAUSED":
                    raise ValueError("Only a paused session can be resumed")
                self.session["state"] = "ACTIVE"
                self.session["pause_reason"] = None
                self.event(EventType.SESSION_RESUMED, "Session resumed.", now)
            elif action == "break":
                if self.session["state"] != "ACTIVE":
                    raise ValueError("Start a break from an active session")
                self.session["state"] = "BREAK"
                self.session["break_started"] = now
                self.session["breaks"] += 1
                self.event(EventType.BREAK_STARTED, "Take a moment away from your screen.", now)
            elif action == "finish_break":
                if self.session["state"] != "BREAK":
                    raise ValueError("No break is in progress")
                actual = max(0, now - self.session.get("break_started", now))
                self.session["state"] = "ACTIVE"
                self.session["pause_reason"] = None
                self.session["screen_seconds"] = 0.0
                if actual >= self.settings.break_duration_seconds:
                    self.session["continuous_sitting_seconds"] = 0.0
                self.event(EventType.BREAK_FINISHED, f"Break completed ({round(actual)} seconds).", now, restorative=actual >= self.settings.break_duration_seconds)
            self.condition_since.clear()
            self._persist_session(now)
            self._actuate(now)
            return self.state(now)

    def _warn(self, rule: WarningRule, ctx: RuleContext, now: float) -> bool:
        """Evaluate one rule with debounce and cooldown; return whether it fired."""
        key = rule.key
        condition = rule.condition(ctx)
        duration = 0.0 if rule.duration_setting is None else float(getattr(ctx.settings, rule.duration_setting))
        if not condition:
            self.condition_since.pop(key, None)
            elapsed = 0.0
        else:
            elapsed = now - self.condition_since.setdefault(key, now)
        cooldown = ctx.settings.warning_cooldown_seconds
        self.rules.append({"id": key, "active": bool(condition), "elapsed_seconds": round(elapsed, 1), "threshold_seconds": round(duration, 1), "cooldown_remaining_seconds": max(0, round(cooldown - (now - self.last_warning.get(key, -1e20)), 1))})
        if not condition or elapsed < duration or now - self.last_warning.get(key, -1e20) < cooldown:
            return False
        self.last_warning[key] = now
        beep = rule.beeps and ctx.settings.buzzer_enabled and ctx.active
        if beep:
            self.buzzer_until = now + 1.0
        self.event(key, rule.message, now, "warning", session_id=self.session["id"] if self.session else None, beep=beep)
        self.metrics["warning_counts"][key] = self.metrics["warning_counts"].get(key, 0) + 1
        if self.session and rule.session_counter is not None:
            self.session[rule.session_counter] += 1
        return True

    def _actuate(self, now: float) -> None:
        # The bounded warning buzzer is the only output; there is no lamp or fan.
        active = self.present and self.session is not None and self.session["state"] == "ACTIVE"
        self.actuators["buzzer"] = bool(self.settings.buzzer_enabled and active and now < self.buzzer_until)

    def step(self, now: float, telemetry: Mapping[str, object] | None = None) -> SamplePoint | None:
        """Process one tick at UTC epoch seconds; safe to call with an injected clock."""
        with self.lock:
            if now < self.last_step:
                self.metrics["clock_regressions"] += 1
                raise ValueError("Engine clock must not move backwards")
            settings = self.settings
            dt = now - self.last_step
            # Account only the previous observed state. Missing hardware does not
            # fabricate hours of successful sitting after a network outage.
            if self.mode == "hardware" or self.vision_source == "pc_camera" or self.scenario == "network_offline":
                self._account(min(dt, max(0, self.observation_valid_until - self.last_step)))
                if dt > settings.sensor_stale_seconds:
                    self.condition_since.clear()
            else:
                self._account(dt)
            self.last_step = now
            if self.mode == "demo":
                self._simulate(now)
            if telemetry:
                # Injected telemetry may name any source (simulator and tests);
                # adapters use ingest_internal().
                for source, payload in telemetry.items():
                    self._ingest_checked(source, payload, now)
            previous_vision = self.sensors["vision_available"]
            self._refresh_sensors(now)
            expiries = [self._expiry(source) for source in self.sources.values() if self._fresh(source, now)]
            self.observation_valid_until = min(expiries) if expiries else now
            self.present = self._fuse_presence()
            if self.present:
                self.occupancy = "USER_PRESENT"
                self.absent_since = None
                if settings.auto_session and not self.session and not self.auto_suppressed:
                    self._start_session(now)
                if self.session and self.session["state"] == "PAUSED" and self.session["pause_reason"] == "away":
                    self.session["state"] = "ACTIVE"
                    self.session["pause_reason"] = None
                    self.event(EventType.SESSION_RESUMED, "Welcome back. Session resumed automatically.", now)
            else:
                self.absent_since = now if self.absent_since is None else self.absent_since
                self.occupancy = "TEMPORARILY_AWAY" if self.session else "EMPTY"
                if self.session and self.session["state"] == "ACTIVE" and now - self.absent_since >= settings.occupancy_pause_seconds:
                    self.session["state"] = "PAUSED"
                    self.session["pause_reason"] = "away"
                    self.event(EventType.SESSION_PAUSED, "Desk unoccupied. Session paused automatically.", now)
                if self.session and now - self.absent_since >= settings.occupancy_end_minutes * 60:
                    self._end_session(now, "absence_timeout")
                    self.occupancy = "EMPTY"
                if now - self.absent_since >= settings.break_duration_seconds and self.session:
                    self.session["continuous_sitting_seconds"] = 0.0
                    self.session["screen_seconds"] = 0.0
                self.auto_suppressed = False
            if previous_vision and not self.sensors["vision_available"]:
                self.event(EventType.VISION_OFFLINE, "Vision unavailable. Chair and environmental sensing continue.", now, "warning")
            elif not previous_vision and self.sensors["vision_available"]:
                self.event(EventType.VISION_ONLINE, "Local pose metadata is available.", now)
            self.score = self._score()
            active = self.session is not None and self.session["state"] == "ACTIVE" and self.present
            self.rules = []
            ctx = RuleContext(self.sensors, self.session, settings, self.present, active, self.score)
            for rule in WARNING_RULES:
                if self.session is not None or not rule.requires_session:
                    self._warn(rule, ctx, now)
            self._actuate(now)
            if self.last_sample is None or now - self.last_sample >= 1:
                self.last_sample = now
                sensors = self.sensors
                point: SamplePoint = {
                    "timestamp": iso(now), "mode": self.mode, "vision_source": self.vision_source,
                    "vision_input": self._effective_vision_input(),
                    "score": self.score["total"], "score_version": self.score["version"],
                    "score_coverage_percent": self.score["coverage_percent"],
                    "occupied": self.present, "occupancy_input": sensors["occupied"],
                    "vision_confidence": sensors["confidence"],
                    "noise_dbfs": sensors["noise_dbfs"], "temperature_c": sensors["temperature_c"],
                    "humidity_percent": sensors["humidity_percent"], "lux_estimate": sensors["lux_estimate"],
                    "gyro_x": sensors["gyro_x"], "gyro_y": sensors["gyro_y"], "gyro_z": sensors["gyro_z"],
                    "posture": sensors["posture"], "person_detected": sensors["person_detected"],
                    "vision_available": sensors["vision_available"], "fps": sensors["fps"],
                    "buzzer": self.actuators["buzzer"],
                    "session_active": active,
                    "session_seconds": round(self.session["elapsed_seconds"], 2) if self.session else 0.0,
                }
                self.store.sample(now, self.mode, self.session["id"] if self.session else None, point)
                if self.session:
                    self.session["sample_count"] += 1
                self._persist_session(now)
                return point
            self._persist_session(now)
            return None

    def state(self, now: float) -> EngineState:
        with self.lock:
            settings = self.settings
            devices: list[DeviceStatus] = []
            for source_id, spec in SOURCES.items():
                if source_id == CHAIR_MOVEMENT_SOURCE:
                    continue  # Same physical chair; its status follows occupancy below.
                observation = self.sources.get(source_id)
                is_vision = spec.device_id == "vision"
                available = self._fresh(observation, now) and (not is_vision or bool(self.sensors["vision_available"]))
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
            vision = self.sources.get(VISION_SOURCE)
            pc_input = self.vision_source == "pc_camera" and self.vision_input == "pc_camera"
            privacy: PrivacyState = {
                "video_upload": pc_input, "camera_frame_transport": "browser_to_python" if pc_input else "backend_local",
                "cloud_video_upload": False, "audio_recording": False, "cloud_ai_consent": settings.cloud_ai_consent,
                "stored_data": "Derived sensor metadata and aggregate session statistics only"}
            health: HealthState = {
                "mqtt": "demo" if self.mode == "demo" else "not_configured", "influxdb": "not_configured",
                "ai": "consent_required" if not settings.cloud_ai_consent else "not_configured",
                "storage": "local_sqlite", "vision": "online" if self.sensors["vision_available"] else "offline"}
            return {
                "mode": self.mode, "vision_source": self.vision_source, "vision_input": self._effective_vision_input(),
                "vision_last_seen": iso(vision.seen) if vision else None, "now": iso(now),
                "running": bool(session and session["state"] == "ACTIVE"), "scenario": self.scenario,
                "occupancy": self.occupancy, "sensors": deepcopy(self.sensors), "score": deepcopy(self.score),
                "session": session, "actuators": deepcopy(self.actuators), "devices": devices,
                "events": self.store.events(30, mode=self.mode), "settings": settings.model_dump(),
                "rules": deepcopy(self.rules), "privacy": privacy, "health": health}

    def session_aggregates(self, session: SessionRecord) -> dict[str, float | int | None]:
        # Deliberate allowlist is the entire cloud boundary. No samples, event
        # timeline, frame, audio, identifiers, or occupancy history are included.
        return {"session_minutes": round(session.get("elapsed_seconds", 0) / 60, 1), "study_condition_score": session.get("average_score"), "good_posture_percent": session.get("good_posture_percent"), "slouch_events": session.get("slouch_events", 0), "breaks": session.get("breaks", 0), "noise_warning_minutes": round(session.get("noise_warning_seconds", 0) / 60, 1), "average_temperature": session.get("average_temperature")}

    def observed_metrics(self) -> JsonObject:
        with self.lock:
            latencies = sorted(self.metrics["latencies_ms"])
            return {"telemetry_messages": self.metrics["telemetry_messages"], "invalid_messages": self.metrics["invalid_messages"], "observed_fps": self.sensors["fps"], "vision_source": self.vision_source, "vision_input": self._effective_vision_input(), "vision_confidence": self.sensors["confidence"], "ingestion_latency_ms": {"mean": round(sum(latencies) / len(latencies), 2) if latencies else None, "p95": round(latencies[max(0, math.ceil(.95 * len(latencies)) - 1)], 2) if latencies else None, "samples": len(latencies), "note": "Measured only for sources that send an ISO timestamp (in-process sources send none); synchronized clocks required. Simulator has no measured hardware latency."}, "warning_counts": deepcopy(self.metrics["warning_counts"]), "posture_accuracy": None, "note": ("PC camera FPS is measured by the Python backend; environment and chair remain simulated. " if self.vision_source == "pc_camera" else "") + "Accuracy and MAE require labeled ground truth; no benchmark values are fabricated.", "mode": self.mode}
