"""Pure-logic subject selection from MediaPipe pose landmarks."""
from __future__ import annotations

import math
from collections.abc import Sequence
from typing import cast

from backend.models import JsonObject
from .contract import PosturePrediction

TORSO = (11, 12, 23, 24)
NOSE = 0


def prediction_center_x(prediction: PosturePrediction) -> float | None:
    """Return the normalized subject center supplied by any posture model."""
    if not prediction.person_detected:
        return None
    if prediction.person_box is not None:
        return (prediction.person_box[0] + prediction.person_box[2]) / 2
    if prediction.keypoints is None:
        return None
    left = prediction.keypoints.get("left_shoulder")
    right = prediction.keypoints.get("right_shoulder")
    if left is None or right is None:
        return None
    return (left[0] + right[0]) / 2


def _number(value: object) -> float:
    # float() raises TypeError/ValueError for anything unusable; callers handle both.
    return float(cast(float, value))


def _visible_point(
    pose: Sequence[object], index: int, min_visibility: float
) -> tuple[float, float] | None:
    if index >= len(pose):
        return None
    raw = pose[index]
    if not isinstance(raw, dict):
        return None
    lm = cast(JsonObject, raw)
    try:
        x = _number(lm["x"])
        y = _number(lm["y"])
        vis = _number(lm["visibility"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)) or math.isnan(vis):
        return None
    if vis < min_visibility or not 0.0 <= x <= 1.0:
        return None
    return x, y


def subject_center_x(pose: Sequence[object], min_visibility: float = 0.5) -> float | None:
    pts = [_visible_point(pose, i, min_visibility) for i in TORSO]
    xs = [p[0] for p in pts if p is not None]
    if xs:
        return sum(xs) / len(xs)
    nose = _visible_point(pose, NOSE, min_visibility)
    return nose[0] if nose is not None else None


def _area(pose: Sequence[object], min_visibility: float = 0.5) -> float | None:
    pts = [p for p in (_visible_point(pose, i, min_visibility) for i in range(len(pose))) if p]
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (max(xs) - min(xs)) * (max(ys) - min(ys))


def choose_subject(poses: Sequence[Sequence[object]]) -> int | None:
    best, best_area = None, -1.0
    for i, pose in enumerate(poses):
        area = _area(pose)
        if area is not None and area > best_area:
            best, best_area = i, area
    return best


def tracking_error(center_x: float | None) -> float | None:
    if center_x is None:
        return None
    return max(-1.0, min(1.0, (center_x - 0.5) / 0.5))
