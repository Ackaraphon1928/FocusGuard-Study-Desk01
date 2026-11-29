"""Record types shared by the posture classifier modules and the vision service."""
from __future__ import annotations

from typing import Any, Protocol, TypeAlias, TypedDict, TypeGuard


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


# Declared typing exception (pending P3): the classifier's camelCase result,
# frame and baseline records are large, optional-heavy and merged dynamically,
# so their values stay Any. This is the only such alias; use it everywhere
# these records appear. State and metadata elsewhere are JsonObject.
ClassifierRecord: TypeAlias = dict[str, Any]


def is_record(value: object) -> TypeGuard[ClassifierRecord]:
    """Narrow untrusted decoded data to a classifier record; callers check the fields."""
    return isinstance(value, dict)


def is_landmark(value: object) -> TypeGuard[Landmark]:
    """Narrow untrusted decoded data to a landmark; callers check the fields."""
    return isinstance(value, dict)


class ClassifierLike(Protocol):
    """The slice of PostureClassifier that the vision worker and calibration files use."""

    def update(self, frame: ClassifierRecord) -> ClassifierRecord: ...

    def start_calibration(self) -> None: ...

    def set_view(self, view: str) -> None: ...

    def export_calibration(self) -> ClassifierRecord: ...

    def load_calibration(self, payload: ClassifierRecord) -> None: ...
