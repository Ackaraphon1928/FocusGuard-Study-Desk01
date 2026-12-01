"""Model-independent posture predictions for local vision and pan tracking."""

from dataclasses import dataclass
import math
from numbers import Integral, Real
from typing import Callable, Literal, Mapping, Protocol, TypeAlias, get_args

import numpy as np
from numpy.typing import NDArray

from ..models import PostureLabel
from .records import CalibrationStatus, Landmarks, PostureResult, Subject

Box: TypeAlias = tuple[float, float, float, float]
Point: TypeAlias = tuple[float, float]
BGRImage: TypeAlias = NDArray[np.uint8]
Capability: TypeAlias = Literal[
    "person_box", "keypoints", "calibration", "camera_configuration", "frame_observation",
    "motion_suspension", "frame_context", "preview_landmarks", "local_details",
    "pan_invalidates_calibration",
]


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


class CameraConfiguredPostureModel(PostureModel, Protocol):
    """Configure the native or browser camera profile before processing frames."""

    def configure_camera(self, *, pan: bool, profile: str) -> None: ...


class FrameObservingPostureModel(PostureModel, Protocol):
    """Observe tracking geometry before deciding whether a capture can be classified.

    The service calls ``observe``, then updates the pan tracker from that observation (through
    ``LocalVisionService._track_pan``, so a hand-in's hold applies), and calls ``predict_still`` only
    when the camera is not moving; with ``motion_suspension`` it calls ``suspend`` otherwise.
    """

    def observe(self, frame: BGRImage, timestamp_ms: int) -> PosturePrediction: ...
    def predict_still(self, frame: BGRImage, observation: PosturePrediction,
                      timestamp_ms: int) -> PosturePrediction: ...


class MotionSuspendingPostureModel(FrameObservingPostureModel, Protocol):
    """Discard temporal evidence on motion. The next accepted still frame resumes processing."""

    def suspend(self) -> None: ...


class PanCalibrationPostureModel(CalibratablePostureModel, MotionSuspendingPostureModel, Protocol):
    """A servo pulse invalidates the upright reference for the previous camera angle."""

    def invalidate_pan_calibration(self) -> None: ...


class FrameCancelled(Exception):
    """A camera control invalidated a capture while its inference was running."""


class FrameContextPostureModel(PostureModel, Protocol):
    """Supply capture context and detailed results for single-pass inference."""

    def set_frame_context(self, *, timestamp_ms: int, camera_moving: bool,
                          accept_frame: Callable[[], bool]) -> None: ...

    @property
    def last_result(self) -> PostureResult | None: ...

    @property
    def last_inference_ms(self) -> float: ...


class PreviewLandmarksModel(PostureModel, Protocol):
    """Supply landmarks for in-process rendering of the optional local preview."""

    def preview_landmarks(self) -> list[Landmarks]: ...


@dataclass(frozen=True)
class LocalPostureDetails:
    subject: Subject
    candidate: PostureLabel
    phone_detected: bool | None
    phone_in_hand_agreement: float | None = None


class LocalPostureDetailsModel(PostureModel, Protocol):
    """Supply local frame details outside the engine posture prediction."""

    def local_posture_details(self) -> LocalPostureDetails: ...


def validate_model_capabilities(model: PostureModel) -> None:
    """Reject incomplete frame hooks before opening the camera."""
    hooks: dict[Capability, tuple[str, ...]] = {
        "camera_configuration": ("configure_camera",),
        "frame_observation": ("observe", "predict_still"),
        "motion_suspension": ("suspend",),
        "pan_invalidates_calibration": ("invalidate_pan_calibration",),
        "frame_context": ("set_frame_context",),
        "preview_landmarks": ("preview_landmarks",),
        "local_details": ("local_posture_details",),
    }
    for capability, methods in hooks.items():
        if capability in model.capabilities:
            for method in methods:
                if not callable(getattr(model, method, None)):
                    raise ValueError(f"Posture model {model.name} declares {capability} without {method}()")
    if "pan_invalidates_calibration" in model.capabilities and not {"calibration", "motion_suspension"} <= model.capabilities:
        raise ValueError("pan_invalidates_calibration requires calibration and motion_suspension")
    if "pan_invalidates_calibration" in model.capabilities and "frame_context" in model.capabilities:
        raise ValueError("pan_invalidates_calibration cannot be combined with frame_context")
    if "motion_suspension" in model.capabilities and "frame_observation" not in model.capabilities:
        raise ValueError("motion_suspension requires frame_observation")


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
