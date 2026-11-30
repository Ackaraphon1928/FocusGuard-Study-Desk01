"""Model-independent posture predictions for local vision and pan tracking."""

from dataclasses import dataclass
import math
from numbers import Integral, Real
from typing import Literal, Mapping, Protocol, TypeAlias, get_args

import numpy as np
from numpy.typing import NDArray

from ..models import PostureLabel
from .records import CalibrationStatus

Box: TypeAlias = tuple[float, float, float, float]
Point: TypeAlias = tuple[float, float]
BGRImage: TypeAlias = NDArray[np.uint8]
Capability: TypeAlias = Literal["person_box", "keypoints", "calibration"]


@dataclass(frozen=True)
class PosturePrediction:
    """One model's observation; coordinates are normalized to the frame."""

    label: PostureLabel
    confidence: float
    person_detected: bool
    person_count: int
    person_box: Box | None
    keypoints: Mapping[str, Point] | None
    calibrating: bool
    model: str


class PostureModel(Protocol):
    """Minimum model interface; features beyond it are capability-dependent."""

    name: str
    capabilities: frozenset[Capability]

    def predict(self, frame: BGRImage) -> PosturePrediction: ...
    def close(self) -> None: ...


class CalibratablePostureModel(PostureModel, Protocol):
    """Optional calibration controls. Models may also implement load_calibration and
    export_calibration to support private handoff and local persistence.
    """

    def start_calibration(self) -> None: ...
    def calibration_status(self) -> CalibrationStatus: ...


def _coordinate(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    number = float(value)
    return math.isfinite(number) and 0 <= number <= 1


def _person_count(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, Integral) and int(value) >= 0


def _name(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def validate_prediction(prediction: PosturePrediction, model: PostureModel) -> PosturePrediction:
    """Reject an invalid or undeclared output; confidence policy belongs to the engine."""
    if prediction.label not in get_args(PostureLabel):
        raise ValueError("unknown posture label")
    if not _coordinate(prediction.confidence):
        raise ValueError("confidence must be finite and between zero and one")
    if type(prediction.person_detected) is not bool or not _person_count(prediction.person_count):
        raise ValueError("invalid person detection or count")
    if type(prediction.calibrating) is not bool or not _name(prediction.model):
        raise ValueError("invalid calibration state or model name")
    if prediction.calibrating and "calibration" not in model.capabilities:
        raise ValueError("model did not declare calibration")
    if prediction.person_box is not None:
        if "person_box" not in model.capabilities:
            raise ValueError("model did not declare person_box")
        if len(prediction.person_box) != 4 or not all(_coordinate(value) for value in prediction.person_box):
            raise ValueError("invalid normalized person box")
        x0, y0, x1, y1 = prediction.person_box
        if x0 >= x1 or y0 >= y1:
            raise ValueError("person box must have positive area")
    if prediction.keypoints is not None:
        if "keypoints" not in model.capabilities:
            raise ValueError("model did not declare keypoints")
        for name, point in prediction.keypoints.items():
            if not _name(name) or len(point) != 2 or not all(_coordinate(value) for value in point):
                raise ValueError("invalid normalized keypoint")
    return prediction
