"""Desk sources: validated ingest, per-source freshness and the merged sensor snapshot.

The registry holds no lock and never reads the clock. The engine calls it under
its own lock and passes ``now``; the settings callable returns the engine's
current settings, which ``patch_settings`` replaces.

Each source (see ``models.SOURCES``) keeps only its latest accepted snapshot and
expires on its own: after ``sensor_stale_seconds`` from its capture, or at the
``valid_until`` its sender gave. Missing data stays unknown and is never 0.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
import math
from typing import Literal, TypedDict

from pydantic import ValidationError

from .._narrow import json_object
from ..models import (
    ACCEL_FIELDS,
    ACTIVITY_SOURCE,
    CHAIR_MOVEMENT_SOURCE,
    GYRO_AXES,
    MOVEMENT_FIELDS,
    SOURCES,
    VISION_SOURCE,
    PostureLabel,
    Scalar,
    SensorSnapshot,
    Settings,
    SourceObservation,
    describe,
    iso,
)
from ..study_score import POSTURE_POINTS

GYRO_FIELDS = frozenset(GYRO_AXES)
MOVEMENT_FIELD_SET = frozenset(MOVEMENT_FIELDS)
POSTURE_LABELS: tuple[PostureLabel, ...] = ("GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT", "NO_PERSON", "UNKNOWN")
LATENCY_WINDOW = 1000


class IngestAck(TypedDict):
    accepted: bool
    source: str
    timestamp: str


class SourceMetrics(TypedDict):
    telemetry_messages: int
    invalid_messages: int
    latencies_ms: list[float]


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


def _text(data: Mapping[str, Scalar], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _tier(data: Mapping[str, Scalar]) -> int | None:
    value = data.get("activity_tier")
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _occupied(data: Mapping[str, Scalar]) -> Literal[0, 1] | None:
    value = data.get("occupied")
    if isinstance(value, bool):
        return None
    return 1 if value == 1 else 0 if value == 0 else None


def _new_metrics() -> SourceMetrics:
    return {"telemetry_messages": 0, "invalid_messages": 0, "latencies_ms": []}


class SourceRegistry:
    """The latest observation of every desk source and the telemetry counters."""

    def __init__(self, settings: Callable[[], Settings]) -> None:
        self._settings = settings
        self.observations: dict[str, SourceObservation] = {}
        self.metrics: SourceMetrics = _new_metrics()
        self.last_error: str | None = None

    def ingest(self, source: str, payload: object, now: float, *,
               captured: float | None = None, valid_until: float | None = None) -> IngestAck:
        """Validate and keep one source snapshot; count and re-raise any rejection as ValueError."""
        try:
            if source not in SOURCES:
                raise ValueError("Unknown telemetry source")
            return self._ingest(source, payload, now, captured, valid_until)
        except (ValueError, TypeError) as exc:
            self.metrics["invalid_messages"] += 1
            self.last_error = str(exc)
            raise ValueError(str(exc)) from exc

    def _ingest(self, source: str, payload: object, now: float, captured_at: float | None,
                valid_until: float | None) -> IngestAck:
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
            self.metrics["latencies_ms"] = self.metrics["latencies_ms"][-LATENCY_WINDOW:]
        previous = self.observations.get(source)
        if previous and captured < previous.captured:
            if source == ACTIVITY_SOURCE:  # a slow verdict that a newer one already replaced
                return {"accepted": False, "source": source, "timestamp": iso(now)}
            raise ValueError("Out-of-order telemetry rejected")
        # Payloads are snapshots. Omitted fields become unknown instead of leaving
        # an old numeric reading artificially fresh after a sensor fails.
        sensor_data = {key: value for key, value in values.items() if key in spec.sensor_fields}
        if not sensor_data:
            raise ValueError("Telemetry contains no sensor metadata")
        self.observations[source] = SourceObservation(
            data=sensor_data, seen=now, captured=captured, valid_until=valid_until,
            diagnostics={key: value for key, value in values.items() if key in spec.diagnostic_fields})
        self.metrics["telemetry_messages"] += 1
        return {"accepted": True, "source": source, "timestamp": iso(now)}

    def clear(self, source: str) -> None:
        """Make a source unavailable now; a known source that is already absent is fine."""
        if source not in SOURCES:
            raise ValueError("Unknown source")
        self.observations.pop(source, None)

    def clear_all(self) -> None:
        self.observations.clear()

    def reset_metrics(self) -> None:
        self.metrics = _new_metrics()

    def expiry(self, obs: SourceObservation) -> float:
        if obs.valid_until is not None:
            return obs.valid_until
        return min(obs.captured, obs.seen) + self._settings().sensor_stale_seconds

    def fresh(self, obs: SourceObservation | None, now: float) -> bool:
        return obs is not None and now <= self.expiry(obs)

    def valid_until(self, now: float) -> float:
        """The earliest expiry among fresh observations, or ``now`` when none is fresh."""
        expiries = [self.expiry(obs) for obs in self.observations.values() if self.fresh(obs, now)]
        return min(expiries) if expiries else now

    def vision(self) -> SourceObservation | None:
        return self.observations.get(VISION_SOURCE)

    def pc_camera_present(self, now: float) -> bool:
        """One fresh, confident, unambiguous camera person (the PC camera's occupancy vote)."""
        source = self.vision()
        if not source:
            return False
        settings = self._settings()
        stale = settings.sensor_stale_seconds
        data = source.data
        return (now - source.seen <= stale and now - source.captured <= stale
                and data.get("vision_available") is True and data.get("person_detected") is True
                and (_float(data, "confidence") or 0) >= settings.confidence_min
                and not source.diagnostics.get("ambiguous_people"))

    def snapshot(self, now: float, *, pc_camera: bool) -> SensorSnapshot:
        """Merge the fresh sources into one sensor snapshot; unreliable vision gives UNKNOWN."""
        settings = self._settings()
        fresh = {name: source.data for name, source in self.observations.items() if self.fresh(source, now)}
        merged: dict[str, Scalar] = {"posture": "UNKNOWN", "vision_available": False}
        for data in fresh.values():
            merged.update({key: value for key, value in data.items() if key not in MOVEMENT_FIELD_SET})
        if VISION_SOURCE in fresh and "vision_available" not in fresh[VISION_SOURCE]:
            merged["vision_available"] = True
        sensors: SensorSnapshot = {
            "person_detected": _flag(merged, "person_detected"), "posture": _posture(merged),
            "confidence": _float(merged, "confidence"), "fps": _float(merged, "fps"),
            "vision_available": _flag(merged, "vision_available"), "lux_estimate": _float(merged, "lux_estimate"),
            "temperature_c": _float(merged, "temperature_c"), "humidity_percent": _float(merged, "humidity_percent"),
            "noise_dbfs": _float(merged, "noise_dbfs"), "occupied": _occupied(merged),
            "gyro_x": None, "gyro_y": None, "gyro_z": None,
            "accel_x": None, "accel_y": None, "accel_z": None, "accel_dyn_g": None,
            "activity": _text(merged, "activity"), "activity_confidence": _float(merged, "activity_confidence"),
            "activity_tier": _tier(merged), "activity_check_id": _text(merged, "activity_check_id"),
            "phone_parked": _flag(merged, "phone_parked"),
        }
        # Movement is context only while the chair reports itself occupied; a
        # partial triad is unavailable rather than padded with zeros.
        movement = fresh.get(CHAIR_MOVEMENT_SOURCE, {})
        gyro_x, gyro_y, gyro_z = (_float(movement, axis) for axis in GYRO_AXES)
        if sensors["occupied"] == 1 and gyro_x is not None and gyro_y is not None and gyro_z is not None:
            sensors["gyro_x"], sensors["gyro_y"], sensors["gyro_z"] = gyro_x, gyro_y, gyro_z
        accel_x, accel_y, accel_z, accel_dyn_g = (_float(movement, field) for field in ACCEL_FIELDS)
        if (
            sensors["occupied"] == 1
            and accel_x is not None
            and accel_y is not None
            and accel_z is not None
            and accel_dyn_g is not None
        ):
            sensors["accel_x"] = accel_x
            sensors["accel_y"] = accel_y
            sensors["accel_z"] = accel_z
            sensors["accel_dyn_g"] = accel_dyn_g
        if not sensors["vision_available"]:
            sensors["posture"] = "UNKNOWN"
            sensors["person_detected"] = None
            sensors["confidence"] = None
            sensors["fps"] = None
            sensors["lux_estimate"] = None
        elif sensors["posture"] != "UNKNOWN":
            no_person = sensors["posture"] == "NO_PERSON" and sensors["person_detected"] is False
            reliable_pose = (sensors["posture"] in POSTURE_POINTS and sensors["person_detected"] is True
                             and (sensors["confidence"] or 0) >= settings.confidence_min)
            if not (no_person or reliable_pose):
                sensors["posture"] = "UNKNOWN"
        vision = self.vision()
        diagnostics = vision.diagnostics if vision else {}
        if diagnostics.get("ambiguous_people") or diagnostics.get("camera_moving"):
            # A moving camera (pan tracking) or several people cannot give a
            # trustworthy pose.
            sensors["posture"] = "UNKNOWN"
        if pc_camera and not self.pc_camera_present(now):
            # Also applies when the environmental simulator is paused by the
            # network-offline scenario. Old synthetic votes cannot outlive pose.
            sensors["occupied"] = 0 if sensors["posture"] == "NO_PERSON" else None
        return sensors
