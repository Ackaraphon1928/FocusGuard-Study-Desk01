"""Canonical posture rules for the backend's local camera, on a PC or on the Raspberry Pi.

Python port of the accepted, personally calibrated webcam rules. Landmark
confidence describes detection reliability, never clinical accuracy. This
module deliberately depends only on the standard library.
"""
from __future__ import annotations

import math
from copy import deepcopy
from statistics import median
from typing import Literal, TypeGuard, TypedDict, cast

from .._narrow import json_object
from ..models import MIN_PHONE_SCORE, JsonObject
from .records import (Baseline, CalibrationExport, Geometry, HeadOnlyGeometry, Landmark, Landmarks,
                      PoseFrame, PoseGeometry, PostureResult, Subject, TorsoBaseline, TorsoOnlyGeometry,
                      TorsoSignals, UpperBody, UpperDepth)
from .subject import select_subject
from .head_bow import extract_head_bow, pronounced_head_bow, validate_head_bow
from .torso_posture import classify_torso, stable_torso, torso_reference, validate_torso

# Landmark x/y/z only (classifier records need no exemption): they are indexed
# after _in_frame, _world_point or _upper_depth's z check proved them finite, or
# on _image/_midpoint points that set all three, which pyright cannot see.
# pyright: reportTypedDictNotRequiredAccess=false

MIN_VISIBILITY = 0.6
MAX_FRAME_GAP_MS = 1_500
MIN_CALIBRATION_MS = 1_200
CALIBRATION_GRACE_MS = 700


def _finite(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _point(points: Landmarks, index: int) -> Landmark | None:
    return points[index] if index < len(points) else None


def _reliability(point: Landmark | None) -> float:
    if not point:
        return 0.0
    values = [point.get("visibility", 0), point.get("presence", 1)]
    return min(values) if all(_finite(v) and 0 <= v <= 1 for v in values) else 0.0


def _in_frame(point: Landmark | None, upper: bool = False) -> bool:
    margin = 0 if upper else 0.015
    return bool(point and _finite(point.get("x")) and _finite(point.get("y"))
                and margin <= point["x"] <= 1 - margin and margin <= point["y"] <= 1 - margin
                and ("z" not in point or _finite(point["z"])))


def _upper_reliability(point: Landmark) -> float:
    visibility, presence = point.get("visibility", 0), point.get("presence", 1)
    if (not all(_finite(v) and 0 <= v <= 1 for v in (visibility, presence))
            or visibility < MIN_VISIBILITY or presence < 0.5):
        return 0.0
    return math.sqrt(visibility * presence)


def _midpoint(a: Landmark, b: Landmark) -> Landmark:
    return {"x": (a["x"] + b["x"]) / 2, "y": (a["y"] + b["y"]) / 2, "z": (a["z"] + b["z"]) / 2}


def _image(point: Landmark, width: float, height: float) -> Landmark:
    return {"x": point["x"] * width, "y": point["y"] * height, "z": 0.0}


def _divide(numerator: float, denominator: float) -> float:
    # Degenerate observations are rejected below. Preserve the source numeric
    # behavior while calculating the diagnostics used by those same gates.
    if denominator == 0:
        return math.nan if numerator == 0 else math.copysign(math.inf, numerator)
    return numerator / denominator


def _finite_fields(record: JsonObject | None, keys: tuple[str, ...]) -> dict[str, float] | None:
    """The named fields when the record has every one as a finite number, else None."""
    if record is None:
        return None
    values: dict[str, float] = {}
    for key in keys:
        value = record.get(key)
        if not _finite(value):
            return None
        values[key] = value
    return values


def _nullable_fields(record: JsonObject | None, keys: tuple[str, ...], *, present: bool) -> dict[str, float | None] | None:
    """The named fields when each is null or finite, else None. A missing key reads as null
    unless ``present`` requires every key to exist."""
    if record is None:
        return None
    values: dict[str, float | None] = {}
    for key in keys:
        if present and key not in record:
            return None
        value = record.get(key)
        if value is not None and not _finite(value):
            return None
        values[key] = value
    return values


def _world_point(point: Landmark | None) -> bool:
    return bool(point and all(_finite(point.get(k)) and abs(point[k]) < 3 for k in ("x", "y", "z"))
                and _reliability(point) >= MIN_VISIBILITY)


def _upper_depth(points: Landmarks, world: Landmarks | None, width: float, height: float) -> UpperDepth:
    """Shoulder-relative neck geometry; neither coordinate origin is camera distance.

    World shoulders remain useful when the hips are hidden. Normalized z has
    approximately x's scale, so its y coordinate needs the image aspect ratio.
    Keep the source explicit: the two estimators are never compared or averaged.
    """
    required = (0, 11, 12)
    sources: list[tuple[str, list[Landmark]]] = []
    if world and all(_world_point(_point(world, i)) for i in required):
        sources.append(("world", [world[i] for i in required]))
    if all(_finite(points[i].get("z")) and abs(points[i]["z"]) < 5 for i in required):
        sources.append(("normalized", [{**points[i], "y": points[i]["y"] * height / width} for i in required]))
    for source, (nose, left, right) in sources:
        span = math.sqrt((left["x"] - right["x"]) ** 2 + (left["y"] - right["y"]) ** 2 + (left["z"] - right["z"]) ** 2)
        if not (0.15 <= span <= 0.8 if source == "world" else 0.08 <= span <= 1.5):
            continue
        shoulder = _midpoint(left, right)
        depth = (shoulder["z"] - nose["z"]) / span
        neck_height = (shoulder["y"] - nose["y"]) / span
        if not (-1.5 <= depth <= 4 and -0.6 <= neck_height <= 2):
            continue
        return {"neckDepthRatio": depth, "neckHeightRatio3d": neck_height,
                "neckInclinationDeg": math.degrees(math.atan2(depth, neck_height)), "neckDepthSource": source}
    return {"neckDepthRatio": None, "neckHeightRatio3d": None,
            "neckInclinationDeg": None, "neckDepthSource": None}


def _upper_geometry(points: Landmarks, width: float, height: float, world: Landmarks | None = None) -> UpperBody | None:
    required = (0, 11, 12)
    if not all(_in_frame(_point(points, i), upper=True) and _upper_reliability(points[i]) >= MIN_VISIBILITY for i in required):
        return None
    nose, left, right = (_image(points[i], width, height) for i in required)
    shoulder = _midpoint(left, right)
    span = math.hypot(left["x"] - right["x"], left["y"] - right["y"])
    head_height = _divide(shoulder["y"] - nose["y"], span)
    head_offset = _divide(nose["x"] - shoulder["x"], span)
    if (span < max(12, width * 0.08) or span > width * 1.15
            or head_height < -0.6 or head_height > 1.6 or abs(head_offset) > 1.5):
        return None
    face_span_ratio = face_reference = head_roll = head_pitch = face_pitch = None
    for a, b, reference in ((7, 8, "ears"), (2, 5, "eyes")):
        if not all(_in_frame(_point(points, i)) and _reliability(points[i]) >= MIN_VISIBILITY for i in (a, b)):
            continue
        first, second = (_image(points[i], width, height) for i in (a, b))
        face_span = math.hypot(first["x"] - second["x"], first["y"] - second["y"])
        if face_span < width * 0.025 or face_span > span * 1.2:
            continue
        face_span_ratio, face_reference = face_span / width, reference
        image_left, image_right = sorted((first, second), key=lambda p: p["x"])
        head_roll = math.degrees(math.atan2(image_right["y"] - image_left["y"], image_right["x"] - image_left["x"]))
        head_pitch = (nose["y"] - (first["y"] + second["y"]) / 2) / face_span
        break
    if all(_in_frame(_point(points, i), upper=True) and _upper_reliability(points[i]) >= MIN_VISIBILITY for i in (2, 5, 9, 10)):
        eye_y = (points[2]["y"] + points[5]["y"]) / 2 * height
        mouth_y = (points[9]["y"] + points[10]["y"]) / 2 * height
        if mouth_y - eye_y > height * 0.025:
            face_pitch = (nose["y"] - eye_y) / (mouth_y - eye_y)
    depth = _upper_depth(points, world, width, height)
    confidence = min(_upper_reliability(points[i]) for i in required)
    if depth["neckDepthSource"] == "world":
        confidence = min(confidence, *(_reliability(cast(Landmarks, world)[i]) for i in required))
    return {
        "shoulderSpanRatio": span / width, "faceSpanRatio": face_span_ratio, "faceReference": face_reference,
        "headHeightRatio": head_height, "headOffsetRatio": head_offset,
        # Fixed-camera, principal-point reference divided by apparent shoulder
        # width. Uniform near/far scaling about the image centre cancels out.
        "headLevelRatio": (nose["y"] - height / 2) / span,
        "shoulderLevelRatio": (shoulder["y"] - height / 2) / span,
        "shoulderAngleDeg": math.degrees(math.atan2(left["y"] - right["y"], abs(left["x"] - right["x"]))),
        "headRollDeg": head_roll, "headPitchRatio": head_pitch, "facePitchRatio": face_pitch,
        "confidence": confidence,
        "neckDepthRatio": depth["neckDepthRatio"], "neckHeightRatio3d": depth["neckHeightRatio3d"],
        "neckInclinationDeg": depth["neckInclinationDeg"], "neckDepthSource": depth["neckDepthSource"],
    }


def extract_pose_geometry(landmarks: Landmarks, width: float, height: float, view: str = "front",
                          world_landmarks: Landmarks | None = None) -> PoseGeometry:
    """Extract reliable, aspect-corrected geometry; do not invent cropped hips."""
    if not _finite(width) or not _finite(height) or width <= 0 or height <= 0:
        return {"geometry": None, "reason": "invalid_frame"}
    if len(landmarks) < 13:
        return {"geometry": None, "reason": "unreliable_landmarks"}
    upper = _upper_geometry(landmarks, width, height, world_landmarks)
    head_bow = extract_head_bow(landmarks, width, height) if view == "front" else None

    def upper_fallback() -> PoseGeometry:
        if upper is None:
            return {"geometry": None, "reason": "invalid_geometry"}
        fallback: Geometry = {
            "trackingMode": "upper_body", "upperBody": upper,
            "headHeightRatio": upper["headHeightRatio"], "headOffsetRatio": upper["headOffsetRatio"],
            "torsoAngleDeg": 0, "shoulderAngleDeg": upper["shoulderAngleDeg"],
            "forwardRatio": None, "neckForwardRatio": None, "confidence": upper["confidence"],
            "forwardSource": "image-plane",
        }
        if head_bow is not None:
            fallback["headBow"] = head_bow
        return {"geometry": fallback, "reason": "reliable_upper_body"}

    sides = ((0, 11, 23), (0, 12, 24))
    side = max(sides, key=lambda ids: min(_reliability(_point(landmarks, i)) for i in ids))
    required = (0, 11, 12) if view == "front" else side
    if any(not _in_frame(_point(landmarks, i), upper=view == "front") for i in required):
        return {"geometry": None, "reason": "cropped_pose"}
    confidence = min((_upper_reliability if view == "front" else _reliability)(landmarks[i]) for i in required)
    if confidence < MIN_VISIBILITY:
        return {"geometry": None, "reason": "unreliable_landmarks"}
    if view == "front" and not all(_in_frame(_point(landmarks, i)) and _reliability(landmarks[i]) >= MIN_VISIBILITY for i in (23, 24)):
        return upper_fallback()
    if view == "front":
        confidence = min(confidence, _reliability(landmarks[23]), _reliability(landmarks[24]))
    nose = _image(landmarks[0], width, height)
    visible_shoulder = landmarks[side[1]]
    left = _image(_point(landmarks, 11) or visible_shoulder, width, height)
    right = _image(_point(landmarks, 12) or visible_shoulder, width, height)
    shoulder = _midpoint(left, right) if view == "front" else _image(landmarks[side[1]], width, height)
    hip = (_midpoint(_image(landmarks[23], width, height), _image(landmarks[24], width, height)) if view == "front"
           else _image(landmarks[side[2]], width, height))
    torso = math.hypot(shoulder["x"] - hip["x"], shoulder["y"] - hip["y"])
    shoulder_span = math.hypot(left["x"] - right["x"], left["y"] - right["y"])
    head_height = _divide(shoulder["y"] - nose["y"], torso)
    if (torso < height * 0.12 or hip["y"] - shoulder["y"] < height * 0.08
            or head_height < -0.05 or head_height > 1.5
            or (view == "front" and not 0.25 <= _divide(shoulder_span, torso) <= 2.2)):
        return upper_fallback() if view == "front" else {"geometry": None, "reason": "invalid_geometry"}
    torso_angle = math.degrees(math.atan2(shoulder["x"] - hip["x"], hip["y"] - shoulder["y"]))
    if abs(torso_angle) > 65:
        return upper_fallback() if view == "front" else {"geometry": None, "reason": "invalid_geometry"}
    both_shoulders = all(_in_frame(_point(landmarks, i)) and _reliability(landmarks[i]) >= MIN_VISIBILITY for i in (11, 12))
    shoulder_angle = (math.degrees(math.atan2(left["y"] - right["y"], abs(left["x"] - right["x"])))
                      if both_shoulders and shoulder_span > height * 0.03 else 0)
    forward = neck_forward = None
    world_indices = (0, 11, 12, 23, 24) if view == "front" else side
    if world_landmarks and all(_world_point(_point(world_landmarks, i)) for i in world_indices):
        world_nose = world_landmarks[0]
        world_shoulder = _midpoint(world_landmarks[11], world_landmarks[12]) if view == "front" else world_landmarks[side[1]]
        world_hip = _midpoint(world_landmarks[23], world_landmarks[24]) if view == "front" else world_landmarks[side[2]]
        world_torso = math.sqrt((world_shoulder["x"] - world_hip["x"]) ** 2 + (world_shoulder["y"] - world_hip["y"]) ** 2
                                + (world_shoulder["z"] - world_hip["z"]) ** 2)
        if 0.12 <= world_torso <= 1.2 and world_hip["y"] - world_shoulder["y"] > 0.05:
            forward = (world_hip["z"] - world_shoulder["z"]) / world_torso
            neck_forward = (world_shoulder["z"] - world_nose["z"]) / world_torso
            if abs(neck_forward) > 1.5:
                forward = neck_forward = None
            else:
                confidence = min(confidence, *(_reliability(world_landmarks[i]) for i in world_indices))
    geometry: Geometry = {
        "trackingMode": "full_body", "headHeightRatio": head_height,
        "headOffsetRatio": (nose["x"] - shoulder["x"]) / torso,
        "torsoAngleDeg": torso_angle, "shoulderAngleDeg": shoulder_angle,
        "forwardRatio": forward, "neckForwardRatio": neck_forward, "confidence": confidence,
        "forwardSource": "image-plane" if view == "side" else "unavailable" if forward is None else "world",
    }
    if upper is not None:
        geometry["upperBody"] = upper
    if head_bow is not None:
        geometry["headBow"] = head_bow
    return {"geometry": geometry, "reason": "reliable_geometry"}


class TemporalPosture:
    """Debounce new labels; never publish a label on an uncertain frame.

    A single weak frame may briefly interrupt an already stable label. Two
    subsequent reliable confirmations can recover it within a bounded interval.
    This does not accelerate a new label or bridge absence/ambiguous ownership.
    """

    def __init__(self, settle_ms: float = 600) -> None:
        self.settle_ms = settle_ms
        self.reset()

    def reset(self) -> None:
        self.candidate = self.current = "UNKNOWN"
        self.started_at: float = 0
        self.last_at: float | None = None
        self.recovery_label: str | None = None
        self.recovery_deadline: float | None = None
        self.recovery_confirmations = 0

    def _clear_recovery(self) -> None:
        self.recovery_label = self.recovery_deadline = None
        self.recovery_confirmations = 0

    def update(self, label: str, timestamp_ms: float) -> str:
        if not _finite(timestamp_ms):
            self.reset()
            return "UNKNOWN"
        if self.last_at is not None and (timestamp_ms <= self.last_at or timestamp_ms - self.last_at > MAX_FRAME_GAP_MS):
            self.reset()
        interval = timestamp_ms - self.last_at if self.last_at is not None else 0
        self.last_at = timestamp_ms
        if label in ("UNKNOWN", "NO_PERSON"):
            # A private recovery opportunity never labels this uncertain frame.
            if (label == "UNKNOWN" and self.current == self.candidate
                    and self.current not in ("UNKNOWN", "NO_PERSON") and interval > 0):
                self.recovery_label = self.current
                self.recovery_deadline = timestamp_ms - interval + min(800, max(300, 3 * interval))
                self.recovery_confirmations = 0
            else:
                self._clear_recovery()
            self.current = self.candidate = label
            self.started_at = timestamp_ms
            return label
        if self.current == "NO_PERSON":
            self.current = "UNKNOWN"
        if self.recovery_label is not None:
            if label != self.recovery_label or timestamp_ms > cast(float, self.recovery_deadline):
                self._clear_recovery()
            else:
                self.recovery_confirmations += 1
                if self.recovery_confirmations >= 2:
                    self.current = label
                    self._clear_recovery()
        if label != self.candidate:
            self.candidate = label
            self.started_at = timestamp_ms
        if timestamp_ms - self.started_at >= self.settle_ms:
            self.current = label
        return self.current


def _optional_median(values: list[float | None], samples: int) -> float | None:
    present = [value for value in values if value is not None]
    return median(present) if len(present) >= samples * 0.8 else None


def _upper_baseline(samples: list[UpperBody]) -> UpperBody | None:
    if not samples:
        return None

    def middle(key: Literal["shoulderSpanRatio", "headHeightRatio", "headOffsetRatio", "shoulderAngleDeg", "confidence"]) -> float:
        return median(s[key] for s in samples)
    count = len(samples)
    reference = next((r for r in ("ears", "eyes") if sum(s["faceReference"] == r for s in samples) >= len(samples) * 0.8), None)
    face_samples = [s for s in samples if s["faceReference"] == reference] if reference else []
    depth_source = next((r for r in ("world", "normalized") if sum(s.get("neckDepthSource") == r for s in samples) >= len(samples) * .8), None)
    depth_samples = [s for s in samples if s.get("neckDepthSource") == depth_source] if depth_source else []
    return {
        "shoulderSpanRatio": middle("shoulderSpanRatio"), "headHeightRatio": middle("headHeightRatio"),
        "headOffsetRatio": middle("headOffsetRatio"), "shoulderAngleDeg": middle("shoulderAngleDeg"),
        "confidence": middle("confidence"), "faceReference": reference,
        "faceSpanRatio": _optional_median([s["faceSpanRatio"] for s in face_samples], count),
        "headRollDeg": _optional_median([s["headRollDeg"] for s in face_samples], count),
        "headPitchRatio": _optional_median([s["headPitchRatio"] for s in face_samples], count),
        "facePitchRatio": _optional_median([s["facePitchRatio"] for s in samples], count),
        "headLevelRatio": _optional_median([s["headLevelRatio"] for s in samples], count),
        "shoulderLevelRatio": _optional_median([s["shoulderLevelRatio"] for s in samples], count),
        "neckDepthSource": depth_source,
        "neckDepthRatio": _optional_median([s.get("neckDepthRatio") for s in depth_samples], count),
        "neckHeightRatio3d": _optional_median([s.get("neckHeightRatio3d") for s in depth_samples], count),
        "neckInclinationDeg": _optional_median([s.get("neckInclinationDeg") for s in depth_samples], count),
    }


class _BaselineCore(TypedDict):
    """The leading Baseline keys, so the optional upper body keeps its saved position."""

    headHeightRatio: float
    headOffsetRatio: float
    torsoAngleDeg: float
    shoulderAngleDeg: float
    confidence: float
    forwardRatio: float | None
    neckForwardRatio: float | None
    trackingMode: str


def _baseline_from(samples: list[Geometry]) -> Baseline:
    def middle(key: Literal["headHeightRatio", "headOffsetRatio", "torsoAngleDeg", "shoulderAngleDeg", "confidence"]) -> float:
        return median(s[key] for s in samples)
    count = len(samples)
    core: _BaselineCore = {
        "headHeightRatio": middle("headHeightRatio"), "headOffsetRatio": middle("headOffsetRatio"),
        "torsoAngleDeg": middle("torsoAngleDeg"), "shoulderAngleDeg": middle("shoulderAngleDeg"),
        "confidence": middle("confidence"),
        "forwardRatio": _optional_median([s["forwardRatio"] for s in samples], count),
        "neckForwardRatio": _optional_median([s["neckForwardRatio"] for s in samples], count),
        "trackingMode": "full_body" if sum(s["trackingMode"] == "full_body" for s in samples) >= len(samples) * 0.8 else "upper_body",
    }
    upper = _upper_baseline([body for s in samples if (body := s.get("upperBody"))])
    result: Baseline = ({**core, "forwardSource": samples[0]["forwardSource"]} if upper is None
                        else {**core, "upperBody": upper, "forwardSource": samples[0]["forwardSource"]})
    head_samples = [bow for s in samples if (bow := s.get("headBow")) is not None]
    if len(head_samples) >= len(samples) * .8:
        def bow_median(key: Literal["noseEarPitchRatio", "eyeEarPitchRatio", "mouthPitchRatio", "headRollDeg", "noseOffsetRatio",
                                    "eyeOffsetRatio", "mouthOffsetRatio", "eyeSpanRatio", "faceSpanRatio", "confidence"]) -> float:
            return median(s[key] for s in head_samples)
        result["headBow"] = {
            "noseEarPitchRatio": bow_median("noseEarPitchRatio"), "eyeEarPitchRatio": bow_median("eyeEarPitchRatio"),
            "mouthPitchRatio": bow_median("mouthPitchRatio"), "headRollDeg": bow_median("headRollDeg"),
            "noseOffsetRatio": bow_median("noseOffsetRatio"), "eyeOffsetRatio": bow_median("eyeOffsetRatio"),
            "mouthOffsetRatio": bow_median("mouthOffsetRatio"), "eyeSpanRatio": bow_median("eyeSpanRatio"),
            "faceSpanRatio": bow_median("faceSpanRatio"), "confidence": bow_median("confidence"),
        }
    return result


def _within(current: float | None, baseline: float | None, limit: float) -> bool:
    """A missing value on either side passes; otherwise the change must stay within the limit."""
    return current is None or baseline is None or abs(current - baseline) <= limit


def _difference(current: float | None, baseline: float | None) -> float | None:
    return current - baseline if current is not None and baseline is not None else None


def _stable_against(sample: Geometry, baseline: Baseline) -> bool:
    a, b = sample.get("upperBody"), baseline.get("upperBody")
    if a and b:
        return (abs(a["shoulderAngleDeg"] - b["shoulderAngleDeg"]) <= 8
                and abs(a["headHeightRatio"] - b["headHeightRatio"]) <= 0.12
                and abs(a["headOffsetRatio"] - b["headOffsetRatio"]) <= 0.12
                and abs(a["shoulderSpanRatio"] / b["shoulderSpanRatio"] - 1) <= 0.12
                and _within(a.get("headLevelRatio"), b.get("headLevelRatio"), .12)
                and _within(a.get("shoulderLevelRatio"), b.get("shoulderLevelRatio"), .12)
                and _within(a["facePitchRatio"], b["facePitchRatio"], 0.15))
    return (abs(sample["torsoAngleDeg"] - baseline["torsoAngleDeg"]) <= 8
            and abs(sample["shoulderAngleDeg"] - baseline["shoulderAngleDeg"]) <= 8
            and abs(sample["headHeightRatio"] - baseline["headHeightRatio"]) <= 0.12
            and abs(sample["headOffsetRatio"] - baseline["headOffsetRatio"]) <= 0.12
            and _within(sample["forwardRatio"], baseline["forwardRatio"], 0.12)
            and _within(sample["neckForwardRatio"], baseline["neckForwardRatio"], 0.12))


def _classify_upper(current: UpperBody, baseline: UpperBody) -> str:
    shoulder_scale = current["shoulderSpanRatio"] / baseline["shoulderSpanRatio"]
    height_drop = baseline["headHeightRatio"] - current["headHeightRatio"]
    comparable = current["faceReference"] is not None and current["faceReference"] == baseline["faceReference"]
    face_scale = (current["faceSpanRatio"] / baseline["faceSpanRatio"] if comparable and current["faceSpanRatio"] is not None and baseline["faceSpanRatio"] is not None else 1)
    pitch_change = _difference(current["facePitchRatio"], baseline["facePitchRatio"])
    ear_pitch_change = _difference(current["headPitchRatio"], baseline["headPitchRatio"]) if comparable else None
    roll = _difference(current["headRollDeg"], baseline["headRollDeg"]) if comparable else None
    roll_change = abs(roll) if roll is not None else 0
    head_lowering = _difference(current.get("headLevelRatio"), baseline.get("headLevelRatio"))
    shoulder_lowering = _difference(current.get("shoulderLevelRatio"), baseline.get("shoulderLevelRatio"))
    depth_comparable = current.get("neckDepthSource") is not None and current.get("neckDepthSource") == baseline.get("neckDepthSource")
    neck_angle_change = (_difference(current.get("neckInclinationDeg"), baseline.get("neckInclinationDeg"))
                         if depth_comparable else None)
    if (abs(current["shoulderAngleDeg"] - baseline["shoulderAngleDeg"]) > 12
            or (roll_change > 18 and abs(current["headOffsetRatio"] - baseline["headOffsetRatio"]) > 0.18)):
        return "LEAN_LEFT_RIGHT"
    if ((pitch_change is not None and pitch_change > 0.14 and height_drop > 0.12)
            or (ear_pitch_change is not None and ear_pitch_change > 0.27 and height_drop > 0.18)
            or current["headHeightRatio"] < min(0.08, baseline["headHeightRatio"] * 0.2)):
        return "SLOUCH"
    if (shoulder_scale < 0.9 and current["headHeightRatio"] - baseline["headHeightRatio"] > 0.09
            and pitch_change is not None and pitch_change < -0.06):
        return "SLOUCH"
    # A reclined/lowered upper body can keep its face upright and preserve the
    # nose-to-shoulder length. Require both landmarks to lower relative to the
    # calibrated camera reference; a change of apparent size alone is harmless.
    if head_lowering is not None and shoulder_lowering is not None and head_lowering > .14 and shoulder_lowering > .10:
        return "SLOUCH"
    # At a different camera distance, apparent growth is no longer usable as
    # approach evidence. Require a large neck change in reliable world geometry
    # AND a raised shoulder level rather than the sinking-body evidence above.
    world_forward = (current.get("neckDepthSource") == "world" and depth_comparable
                     and baseline["headHeightRatio"] > .1
                     and height_drop / baseline["headHeightRatio"] > .30
                     and neck_angle_change is not None and neck_angle_change > 15
                     and shoulder_lowering is not None and shoulder_lowering < -.04)
    if world_forward:
        return "LEAN_FORWARD"
    if height_drop > max(0.1, baseline["headHeightRatio"] * 0.22) and (shoulder_scale > 1.12 or face_scale > 1.18):
        return "LEAN_FORWARD"
    # Corroborate a modest relative neck collapse with inclination in the Z/Y
    # plane. Preserve the approach/forward evidence above; z alone is noisy.
    angle_threshold = 10 if current.get("neckDepthSource") == "world" else 4
    if (baseline["headHeightRatio"] > .1 and height_drop / baseline["headHeightRatio"] > .18
            and neck_angle_change is not None and neck_angle_change > angle_threshold):
        return "SLOUCH"
    if height_drop > 0.16 or (pitch_change is not None and pitch_change > 0.17):
        return "SLOUCH"
    return "GOOD"


class PostureClassifier:
    """Personal calibration, geometry rules and temporal smoothing in one place.

    Result, geometry and baseline records retain the dashboard's camelCase wire protocol.
    Call ``start_calibration`` only while deliberately sitting upright.
    """

    def __init__(self, view: str = "front", calibration_frames: float = 30, settle_ms: float = 600) -> None:
        if view not in ("front", "side"):
            raise ValueError("view must be front or side")
        self.view = view
        self.required_frames = max(30, math.floor(calibration_frames)) if _finite(calibration_frames) else 30
        self.temporal = TemporalPosture(settle_ms)
        self.reset()

    def reset(self) -> None:
        self.calibration_status = "needed"
        self.samples: list[Geometry] = []
        self.torso_samples: list[TorsoSignals] = []
        self.baseline: Baseline | None = None
        self.torso_baseline: TorsoSignals | None = None
        self.calibration_started_at: float | None = None
        self.last_timestamp: float | None = None
        self.last_reliable_at: float | None = None
        self.collection_interrupted = False
        self.subject: Subject = {"index": None, "ambiguous": False, "detected": 0, "reason": "no_person"}
        self.temporal.reset()

    def start_calibration(self) -> None:
        self.reset()
        self.calibration_status = "collecting"

    def set_view(self, view: str) -> None:
        if view not in ("front", "side"):
            raise ValueError("view must be front or side")
        if view != self.view:
            self.view = view
            self.reset()

    def export_calibration(self) -> CalibrationExport:
        """Return only numeric neutral geometry, never images or landmarks."""
        baseline: Baseline | TorsoBaseline | None = self.baseline
        if self.torso_baseline is not None:
            baseline = {"trackingMode": "torso_only", "torso": self.torso_baseline}
        if self.calibration_status != "ready" or baseline is None:
            raise ValueError("Calibration is not ready")
        return {"schema": "focusguard.pose-calibration.v1", "view": self.view,
                "observations": max(self.required_frames, len(self.samples), len(self.torso_samples)),
                "baseline": deepcopy(baseline)}

    def load_calibration(self, raw: object) -> None:
        """Restore a validated baseline for an unchanged camera/person setup.

        Legacy Pi ear-based calibrations are intentionally incompatible. A new
        setup must collect a fresh upright baseline rather than silently reuse
        geometry computed by different rules.
        """
        payload = json_object(raw)
        if payload is None or payload.get("schema") != "focusguard.pose-calibration.v1" or payload.get("view") != self.view:
            raise ValueError("Calibration schema/view mismatch; recalibrate upright")
        baseline = json_object(payload.get("baseline"))
        if baseline is not None and baseline.get("trackingMode") == "torso_only":
            if self.view != "front":
                raise ValueError("Torso calibration requires a front view")
            torso = validate_torso(baseline.get("torso"))
            self.reset()
            self.torso_baseline = torso
            self.calibration_status = "ready"
            return
        numeric = _finite_fields(baseline, ("headHeightRatio", "headOffsetRatio", "torsoAngleDeg", "shoulderAngleDeg", "confidence"))
        if baseline is None or numeric is None:
            raise ValueError("Calibration has missing or nonfinite geometry")
        optional = _nullable_fields(baseline, ("forwardRatio", "neckForwardRatio"), present=True)
        if optional is None:
            raise ValueError("Calibration has invalid depth geometry")
        tracking_mode, forward_source = baseline.get("trackingMode"), baseline.get("forwardSource")
        if (tracking_mode not in ("full_body", "upper_body")
                or forward_source not in ("world", "image-plane", "unavailable")
                or not MIN_VISIBILITY <= numeric["confidence"] <= 1):
            raise ValueError("Calibration has invalid tracking metadata")
        clean: Baseline = {
            "headHeightRatio": numeric["headHeightRatio"], "headOffsetRatio": numeric["headOffsetRatio"],
            "torsoAngleDeg": numeric["torsoAngleDeg"], "shoulderAngleDeg": numeric["shoulderAngleDeg"],
            "confidence": numeric["confidence"],
            "forwardRatio": optional["forwardRatio"], "neckForwardRatio": optional["neckForwardRatio"],
            "trackingMode": tracking_mode, "forwardSource": forward_source,
        }
        raw_upper = baseline.get("upperBody")
        if raw_upper is not None:
            upper = json_object(raw_upper)
            required = _finite_fields(upper, ("shoulderSpanRatio", "headHeightRatio", "headOffsetRatio", "shoulderAngleDeg", "confidence"))
            face_reference = upper.get("faceReference") if upper is not None else None
            optional_upper = _nullable_fields(upper, ("faceSpanRatio", "headRollDeg", "headPitchRatio", "facePitchRatio"), present=True)
            if (upper is None or required is None
                    or required["shoulderSpanRatio"] <= 0 or not MIN_VISIBILITY <= required["confidence"] <= 1
                    or face_reference not in (None, "ears", "eyes")
                    or optional_upper is None
                    or (optional_upper["faceSpanRatio"] is not None and optional_upper["faceSpanRatio"] <= 0)):
                raise ValueError("Calibration has invalid upper-body geometry")
            if "faceReference" not in upper:
                # Preserved behaviour: the check above accepts a missing key, but the
                # copy has always indexed it, so a missing one is a KeyError.
                raise KeyError("faceReference")
            # New relative/Z features are optional for previously saved v1
            # profiles. They become available after an explicit recalibration.
            added = _nullable_fields(upper, ("headLevelRatio", "shoulderLevelRatio", "neckDepthRatio", "neckHeightRatio3d",
                                             "neckInclinationDeg"), present=False)
            if added is None:
                raise ValueError("Calibration has invalid relative/depth geometry")
            depth_source = upper.get("neckDepthSource")
            if depth_source not in (None, "world", "normalized"):
                raise ValueError("Calibration has invalid upper-body depth source")
            limits = {"headLevelRatio": (-30, 30), "shoulderLevelRatio": (-30, 30),
                      "neckDepthRatio": (-1.5, 4), "neckHeightRatio3d": (-.6, 2), "neckInclinationDeg": (-180, 180)}
            if any((value := added[k]) is not None and not low <= value <= high for k, (low, high) in limits.items()):
                raise ValueError("Calibration relative/depth geometry is out of range")
            depths = ("neckDepthRatio", "neckHeightRatio3d", "neckInclinationDeg")
            if any((added[k] is not None) != (depth_source is not None) for k in depths):
                raise ValueError("Calibration depth source and geometry disagree")
            clean["upperBody"] = {
                "shoulderSpanRatio": required["shoulderSpanRatio"], "headHeightRatio": required["headHeightRatio"],
                "headOffsetRatio": required["headOffsetRatio"], "shoulderAngleDeg": required["shoulderAngleDeg"],
                "confidence": required["confidence"],
                "faceSpanRatio": optional_upper["faceSpanRatio"], "headRollDeg": optional_upper["headRollDeg"],
                "headPitchRatio": optional_upper["headPitchRatio"], "facePitchRatio": optional_upper["facePitchRatio"],
                "faceReference": face_reference,
                "headLevelRatio": added["headLevelRatio"], "shoulderLevelRatio": added["shoulderLevelRatio"],
                "neckDepthRatio": added["neckDepthRatio"], "neckHeightRatio3d": added["neckHeightRatio3d"],
                "neckInclinationDeg": added["neckInclinationDeg"],
                "neckDepthSource": depth_source,
            }
        if clean["trackingMode"] == "upper_body" and "upperBody" not in clean:
            raise ValueError("Upper-body calibration requires upper-body geometry")
        if (head_bow := baseline.get("headBow")) is not None:
            clean["headBow"] = validate_head_bow(head_bow)
        self.reset()
        self.baseline = clean
        self.calibration_status = "ready"

    def _result(self, candidate: str, frame: PoseFrame, geometry: Geometry | HeadOnlyGeometry | TorsoOnlyGeometry | None,
                reason: str, *, phone_confidence: float | None = None) -> PostureResult:
        if candidate == "UNKNOWN" and reason not in ("cropped_pose", "unreliable_landmarks", "invalid_geometry"):
            self.temporal.reset()
        posture = self.temporal.update(candidate, frame["timestampMs"])
        head_pending = geometry is not None and geometry.get("trackingMode") == "head_only" and posture != "SLOUCH"
        phone_pending = (candidate == "PHONE") != (posture == "PHONE")
        if head_pending or phone_pending:
            # Keep retained labels from crossing into evidence for a different mode.
            posture = "UNKNOWN"
        return {
            "posture": posture, "candidate": candidate,
            "personDetected": bool(frame["landmarks"]) or frame.get("torso") is not None,
            "confidence": (0 if candidate in ("UNKNOWN", "NO_PERSON") or head_pending or phone_pending
                           else phone_confidence if phone_confidence is not None else geometry["confidence"] if geometry else 0),
            "geometry": geometry,
            "calibration": {"status": self.calibration_status, "frames": max(len(self.samples), len(self.torso_samples)),
                            "required": self.required_frames},
            "reason": reason,
            "subject": deepcopy(self.subject),
        }

    def _clear_collection(self) -> None:
        if self.calibration_status == "collecting":
            self.samples = []
            self.torso_samples = []
            self.calibration_started_at = self.last_reliable_at = None
            self.collection_interrupted = False

    def torso_anchor(self) -> float | None:
        if self.torso_baseline is not None:
            return self.torso_baseline["centerX"]
        return self.torso_samples[-1]["centerX"] if self.torso_samples else None

    def wants_torso(self, frame: PoseFrame) -> bool:
        if self.view != "front":
            return False
        width, height = frame["width"], frame["height"]
        if self.torso_anchor() is not None or width >= 2.25 * height:
            return True
        if self.samples or self.baseline is not None:
            return False
        subject = select_subject(frame["landmarks"], width, height)
        index = subject["index"]
        return index is None or _upper_geometry(frame["landmarks"][index], width, height) is None

    def _update_torso(self, frame: PoseFrame, torso: TorsoSignals) -> PostureResult:
        timestamp = frame["timestampMs"]
        shape: TorsoOnlyGeometry = {"trackingMode": "torso_only", "torso": torso,
                                   "headHeightRatio": None, "headOffsetRatio": None, "torsoAngleDeg": None,
                                   "shoulderAngleDeg": None, "forwardRatio": None, "neckForwardRatio": None,
                                   "forwardSource": "unavailable", "confidence": torso["confidence"]}
        if self.calibration_status == "needed":
            return self._result("UNKNOWN", frame, shape, "torso_calibration_needed")
        if self.calibration_status == "collecting":
            unstable = bool(self.torso_samples and not stable_torso(torso, torso_reference(self.torso_samples)))
            if (unstable or self.samples or (self.collection_interrupted and self.last_reliable_at is not None
                                             and timestamp - self.last_reliable_at > CALIBRATION_GRACE_MS)):
                self._clear_collection()
            if self.calibration_started_at is None:
                self.calibration_started_at = timestamp
            self.collection_interrupted = False
            self.last_reliable_at = timestamp
            self.torso_samples.append(torso)
            if len(self.torso_samples) >= self.required_frames and timestamp - self.calibration_started_at >= MIN_CALIBRATION_MS:
                self.torso_baseline = torso_reference(self.torso_samples)
                self.calibration_status = "ready"
            reason = "calibration_unstable" if unstable else "calibration_complete" if self.torso_baseline else "calibrating"
            return self._result("UNKNOWN", frame, shape, reason)
        if self.torso_baseline is None:
            return self._result("UNKNOWN", frame, shape, "torso_calibration_needed")
        candidate = classify_torso(torso, self.torso_baseline)
        return self._result(candidate, frame, shape, "tracking_torso" if candidate != "UNKNOWN" else "torso_unreliable")

    def update(self, frame: PoseFrame) -> PostureResult:
        timestamp = frame["timestampMs"]
        self.subject = select_subject(frame["landmarks"], frame["width"], frame["height"])
        if not _finite(timestamp):
            self._clear_collection()
            return self._result("UNKNOWN", frame, None, "invalid_frame")
        gap = self.last_timestamp is not None and (timestamp <= self.last_timestamp or timestamp - self.last_timestamp > MAX_FRAME_GAP_MS)
        self.last_timestamp = timestamp
        if gap:
            self._clear_collection()
        torso = frame.get("torso")
        if torso is not None and not frame["landmarks"]:
            self.subject = {"index": None, "ambiguous": False, "detected": 1, "reason": "visible_torso"}
        phone = frame.get("phoneConfidence")
        if (_finite(phone) and MIN_PHONE_SCORE <= phone <= 1 and not self.subject["ambiguous"]
                and (frame["landmarks"] or torso is not None)):
            self._clear_collection()
            return self._result("PHONE", frame, None, "tracking_phone", phone_confidence=phone)
        if self.view == "front" and torso is not None and not self.subject["ambiguous"] and self.baseline is None:
            return self._update_torso(frame, torso)
        if not frame["landmarks"]:
            if self.view == "front" and torso is not None:
                return self._update_torso(frame, torso)
            self.collection_interrupted = True
            if self.last_reliable_at is None or timestamp - self.last_reliable_at > CALIBRATION_GRACE_MS:
                self._clear_collection()
            return self._result("NO_PERSON", frame, None, "no_person")
        if self.subject["ambiguous"] or self.subject["index"] is None:
            self._clear_collection()
            return self._result("UNKNOWN", frame, None, "multiple_people")
        if self.torso_baseline is not None:
            return self._result("UNKNOWN", frame, None, "torso_unreliable")
        worlds = frame.get("worldLandmarks") or []
        index = self.subject["index"]
        extracted = extract_pose_geometry(frame["landmarks"][index], frame["width"], frame["height"], self.view,
                                           worlds[index] if len(worlds) > index else None)
        geometry, reason = extracted["geometry"], extracted["reason"]
        if geometry is None:
            # A pronounced, personally calibrated head bow can remain directly
            # observable when shoulders crop out. This path never infers GOOD,
            # forward lean, torso geometry or a baseline from facial points.
            if (self.view == "front" and self.calibration_status == "ready"
                    and (baseline_bow := cast(Baseline, self.baseline).get("headBow")) is not None):
                head_bow = extract_head_bow(frame["landmarks"][index], frame["width"], frame["height"])
                if head_bow is not None and pronounced_head_bow(head_bow, baseline_bow):
                    head_geometry: HeadOnlyGeometry = {"trackingMode": "head_only", "headBow": head_bow,
                                     "headHeightRatio": None, "headOffsetRatio": None,
                                     "torsoAngleDeg": None, "shoulderAngleDeg": None,
                                     "forwardRatio": None, "neckForwardRatio": None,
                                     "forwardSource": "unavailable", "confidence": head_bow["confidence"]}
                    return self._result("SLOUCH", frame, head_geometry, "tracking_head_bow")
            if self.view == "front" and torso is not None:
                return self._update_torso(frame, torso)
            self.collection_interrupted = True
            if self.last_reliable_at is None or timestamp - self.last_reliable_at > CALIBRATION_GRACE_MS:
                self._clear_collection()
            return self._result("UNKNOWN", frame, None, reason)
        if self.calibration_status == "needed":
            return self._result("UNKNOWN", frame, geometry, "calibration_needed")
        if self.calibration_status == "collecting":
            if (self.torso_samples or (self.collection_interrupted and self.last_reliable_at is not None
                                      and timestamp - self.last_reliable_at > CALIBRATION_GRACE_MS)):
                self._clear_collection()
            self.collection_interrupted = False
            unstable = bool(self.samples and not _stable_against(geometry, _baseline_from(self.samples)))
            if unstable:
                self._clear_collection()
            if self.calibration_started_at is None:
                self.calibration_started_at = timestamp
            self.last_reliable_at = timestamp
            self.samples.append(geometry)
            if len(self.samples) >= self.required_frames and timestamp - self.calibration_started_at >= MIN_CALIBRATION_MS:
                self.baseline = _baseline_from(self.samples)
                self.calibration_status = "ready"
            reason = "calibration_unstable" if unstable else "calibration_complete" if self.baseline else "calibrating"
            return self._result("UNKNOWN", frame, geometry, reason)
        baseline = cast(Baseline, self.baseline)
        if (self.view == "front" and (geometry["trackingMode"] == "upper_body" or baseline["trackingMode"] == "upper_body")
                and (current_upper := geometry.get("upperBody")) and (baseline_upper := baseline.get("upperBody"))):
            return self._result(_classify_upper(current_upper, baseline_upper), frame, geometry, "tracking_upper_body")
        candidate = "GOOD"
        if self.view == "front" and (abs(geometry["torsoAngleDeg"] - baseline["torsoAngleDeg"]) > 12 or abs(geometry["shoulderAngleDeg"] - baseline["shoulderAngleDeg"]) > 12):
            candidate = "LEAN_LEFT_RIGHT"
        elif (self.view == "front" and baseline["forwardRatio"] is not None and geometry["forwardRatio"] is not None
              and geometry["forwardRatio"] - baseline["forwardRatio"] > 0.22):
            candidate = "LEAN_FORWARD"
        elif self.view == "side" and abs(geometry["torsoAngleDeg"] - baseline["torsoAngleDeg"]) > 18:
            direction = 1 if baseline["headOffsetRatio"] > 0 else -1 if baseline["headOffsetRatio"] < 0 else 0
            if abs(baseline["headOffsetRatio"]) < 0.05 or (geometry["torsoAngleDeg"] - baseline["torsoAngleDeg"]) * direction < 0:
                return self._result("UNKNOWN", frame, geometry, "backward_lean_unsupported")
            candidate = "LEAN_FORWARD"
        elif (baseline["headHeightRatio"] - geometry["headHeightRatio"] > 0.15
              or (self.view == "side" and abs(geometry["headOffsetRatio"] - baseline["headOffsetRatio"]) > 0.22)
              or (baseline["neckForwardRatio"] is not None and geometry["neckForwardRatio"] is not None and geometry["neckForwardRatio"] - baseline["neckForwardRatio"] > 0.2)):
            candidate = "SLOUCH"
        return self._result(candidate, frame, geometry, "tracking_2d" if geometry["forwardSource"] == "unavailable" else "tracking")
