"""Record types shared by the posture classifier modules and the vision service."""
from __future__ import annotations

from typing import Literal, Protocol, Required, TypeAlias, TypedDict, TypeGuard

from ..models import JsonObject


class Landmark(TypedDict, total=False):
    """One decoded landmark. Callers validate the fields (finite, in range) before use."""

    x: float
    y: float
    z: float
    visibility: float
    presence: float


Landmarks: TypeAlias = list[Landmark]  # the landmarks of one detected pose


class Subject(TypedDict):
    """Foreground selection result (``select_subject``)."""

    index: int | None
    ambiguous: bool
    detected: int
    reason: str


class HeadBow(TypedDict):
    """Calibrated seven-point face evidence (``head_bow``), in ``HEAD_BOW_FIELDS`` order."""

    noseEarPitchRatio: float
    eyeEarPitchRatio: float
    mouthPitchRatio: float
    headRollDeg: float
    noseOffsetRatio: float
    eyeOffsetRatio: float
    mouthOffsetRatio: float
    eyeSpanRatio: float
    faceSpanRatio: float
    confidence: float


class UpperDepth(TypedDict):
    """Shoulder-relative neck geometry; all None when no estimator is reliable."""

    neckDepthRatio: float | None
    neckHeightRatio3d: float | None
    neckInclinationDeg: float | None
    neckDepthSource: str | None


class UpperBody(TypedDict):
    """Upper-body geometry, live (``_upper_geometry``) or as a baseline median.

    A live frame always has the level ratios; a baseline (or a saved v1 profile)
    may lack them, so they are nullable values here (the keys are always present).
    """

    shoulderSpanRatio: float
    faceSpanRatio: float | None
    faceReference: str | None
    headHeightRatio: float
    headOffsetRatio: float
    headLevelRatio: float | None
    shoulderLevelRatio: float | None
    shoulderAngleDeg: float
    headRollDeg: float | None
    headPitchRatio: float | None
    facePitchRatio: float | None
    confidence: float
    neckDepthRatio: float | None
    neckHeightRatio3d: float | None
    neckInclinationDeg: float | None
    neckDepthSource: str | None


class Geometry(TypedDict, total=False):
    """Body geometry from ``extract_pose_geometry``: full body or the upper-body fallback."""

    trackingMode: Required[str]
    upperBody: UpperBody
    headHeightRatio: Required[float]
    headOffsetRatio: Required[float]
    torsoAngleDeg: Required[float]
    shoulderAngleDeg: Required[float]
    forwardRatio: Required[float | None]
    neckForwardRatio: Required[float | None]
    confidence: Required[float]
    forwardSource: Required[str]
    headBow: HeadBow


class HeadOnlyGeometry(TypedDict):
    """A pronounced calibrated head bow while the body geometry is unavailable."""

    trackingMode: str
    headBow: HeadBow
    headHeightRatio: None
    headOffsetRatio: None
    torsoAngleDeg: None
    shoulderAngleDeg: None
    forwardRatio: None
    neckForwardRatio: None
    forwardSource: str
    confidence: float


class TorsoOnlyGeometry(TypedDict):
    """Visible torso evidence when the front camera cannot see the head."""

    trackingMode: Literal["torso_only"]
    torso: TorsoSignals
    headHeightRatio: None
    headOffsetRatio: None
    torsoAngleDeg: None
    shoulderAngleDeg: None
    forwardRatio: None
    neckForwardRatio: None
    forwardSource: Literal["unavailable"]
    confidence: float


class TorsoBaseline(TypedDict):
    trackingMode: Literal["torso_only"]
    torso: TorsoSignals


class PoseGeometry(TypedDict):
    """``extract_pose_geometry`` output: geometry, or None with the reason."""

    geometry: Geometry | None
    reason: str


class Baseline(TypedDict, total=False):
    """Neutral upright geometry: the calibration median or a validated saved profile."""

    headHeightRatio: Required[float]
    headOffsetRatio: Required[float]
    torsoAngleDeg: Required[float]
    shoulderAngleDeg: Required[float]
    confidence: Required[float]
    forwardRatio: Required[float | None]
    neckForwardRatio: Required[float | None]
    trackingMode: Required[str]
    upperBody: UpperBody
    forwardSource: Required[str]
    headBow: HeadBow


class CalibrationExport(TypedDict):
    """The saved calibration file and private restoration payload; numeric geometry only."""

    schema: str
    view: str
    observations: int
    baseline: Baseline | TorsoBaseline


class CalibrationStatus(TypedDict):
    """Calibration progress reported with every result."""

    status: str
    frames: int
    required: int


class PoseFrame(TypedDict, total=False):
    """One classifier input frame: every detected pose of a single camera image."""

    landmarks: Required[list[Landmarks]]
    worldLandmarks: list[Landmarks]
    timestampMs: Required[float]
    width: Required[float]
    height: Required[float]
    torso: TorsoSignals | None
    phoneConfidence: float | None


class PostureResult(TypedDict):
    """The full ``PostureClassifier.update`` result, in the dashboard's camelCase."""

    posture: str
    candidate: str
    personDetected: bool
    confidence: float
    geometry: Geometry | HeadOnlyGeometry | TorsoOnlyGeometry | None
    calibration: CalibrationStatus
    reason: str
    subject: Subject


def is_landmark(value: object) -> TypeGuard[Landmark]:
    """Narrow untrusted decoded data to a landmark; callers check the fields."""
    return isinstance(value, dict)


class ClassifierLike(Protocol):
    """The slice of PostureClassifier that the vision worker and calibration files use."""

    def update(self, frame: PoseFrame) -> PostureResult: ...

    def start_calibration(self) -> None: ...

    def set_view(self, view: str) -> None: ...

    def export_calibration(self) -> CalibrationExport: ...

    def load_calibration(self, payload: JsonObject) -> None: ...


class TorsoSignals(TypedDict):
    """Image-relative measurements from a visible garment and nearby skin or hair."""

    centerX: float
    span: float
    area: float
    skinX: float | None
    skinLevel: float | None
    skinArea: float
    hairArea: float
    personSpan: float | None
    confidence: float
