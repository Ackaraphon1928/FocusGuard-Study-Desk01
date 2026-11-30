"""Compare the visible torso and optional head fragments with an upright reference."""
from __future__ import annotations

import math
from statistics import median
from typing import Literal, cast

from .._narrow import json_object
from .records import TorsoSignals


_REQUIRED = ("centerX", "span", "area", "skinArea", "hairArea", "confidence")
_OPTIONAL = ("skinX", "skinLevel", "personSpan")


def validate_torso(raw: object) -> TorsoSignals:
    signals = json_object(raw)
    if signals is None:
        raise ValueError("Calibration has missing torso geometry")
    values: dict[str, float | None] = {}
    for key in (*_REQUIRED, *_OPTIONAL):
        value = signals.get(key)
        if key in _OPTIONAL and value is None:
            values[key] = None
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1:
            values[key] = float(value)
        else:
            raise ValueError("Calibration has invalid torso geometry")
    result = cast(TorsoSignals, values)
    if (result["span"] <= 0 or result["area"] <= 0 or result["confidence"] < .6
            or (result["skinX"] is None) != (result["skinLevel"] is None)
            or result["personSpan"] == 0):
        raise ValueError("Calibration has out-of-range torso geometry")
    return result


def torso_reference(samples: list[TorsoSignals]) -> TorsoSignals:
    def optional(values: list[float | None]) -> float | None:
        present = [value for value in values if value is not None]
        return median(present) if len(present) >= .8 * len(samples) else None

    def middle(key: Literal["centerX", "span", "area", "skinArea", "hairArea", "confidence"]) -> float:
        return median(sample[key] for sample in samples)

    return {"centerX": middle("centerX"), "span": middle("span"), "area": middle("area"),
            "skinX": optional([sample["skinX"] for sample in samples]),
            "skinLevel": optional([sample["skinLevel"] for sample in samples]),
            "skinArea": middle("skinArea"), "hairArea": middle("hairArea"),
            "personSpan": optional([sample["personSpan"] for sample in samples]),
            "confidence": middle("confidence")}


def stable_torso(current: TorsoSignals, neutral: TorsoSignals) -> bool:
    current_skin, neutral_skin = current["skinLevel"], neutral["skinLevel"]
    return (abs(current["centerX"] - neutral["centerX"]) <= .055
            and abs(current["span"] / neutral["span"] - 1) <= .16
            and abs(current["area"] / neutral["area"] - 1) <= .25
            and (current_skin is None or neutral_skin is None or abs(current_skin - neutral_skin) <= .08))


def classify_torso(current: TorsoSignals, neutral: TorsoSignals) -> str:
    span_scale = current["span"] / neutral["span"]
    area_scale = current["area"] / neutral["area"]
    neutral_x = neutral["skinX"] if neutral["skinArea"] >= .02 else neutral["centerX"]
    skin_x, skin_level, neutral_level = current["skinX"], current["skinLevel"], neutral["skinLevel"]
    if (skin_x is not None and neutral_x is not None and current["skinArea"] >= .04
            and abs(skin_x - neutral_x) > max(.075, .16 * neutral["span"])):
        return "LEAN_LEFT_RIGHT"
    if (current["skinArea"] >= .015 and current["hairArea"] - neutral["hairArea"] > .006
            or (skin_level is not None and neutral_level is not None and neutral["skinArea"] >= .02
                and current["skinArea"] >= .02 and skin_level - neutral_level > .042)):
        return "SLOUCH"
    # A smaller visible torso corroborated by its silhouette can indicate
    # sitting back. A significant change in size also covers a fully cropped head.
    if span_scale < .82 or (span_scale < .94 and area_scale < .9):
        return "SLOUCH"
    person_span, neutral_span = current["personSpan"], neutral["personSpan"]
    if (person_span is not None and neutral_span is not None and person_span / neutral_span > 1.18
            and span_scale > .9 and area_scale > .75):
        return "LEAN_FORWARD"
    if not stable_torso(current, neutral):
        return "UNKNOWN"
    return "GOOD"
