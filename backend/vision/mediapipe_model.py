"""Adapt the existing local MediaPipe and posture classifier to the model contract."""
from __future__ import annotations

from copy import deepcopy
from collections.abc import Callable, Sequence
import importlib
import math
from pathlib import Path
import time
from typing import Protocol, TypeAlias, TypedDict, cast, get_args

import numpy as np
from numpy.typing import NDArray

from ..models import JsonObject, PostureLabel
from .contract import BGRImage, Box, Capability, FrameCancelled, Point, PosturePrediction, validate_prediction
from .pan_subject import TORSO, choose_subject, subject_center
from .posture import PostureClassifier
from .records import CalibrationExport, CalibrationStatus, ClassifierLike, Landmarks, PostureResult


_Landmarks: TypeAlias = list[list[dict[str, float]]]


class _Pose(TypedDict):
    landmarks: _Landmarks
    worldLandmarks: _Landmarks


class PoseInference(Protocol):
    def detect(self, rgb: NDArray[np.uint8], timestamp_ms: int) -> _Pose: ...
    def close(self) -> None: ...


class _Point(Protocol):
    x: float
    y: float
    z: float
    visibility: float | None
    presence: float | None


class _LandmarkerResult(Protocol):
    pose_landmarks: Sequence[Sequence[_Point]]
    pose_world_landmarks: Sequence[Sequence[_Point]]


class _Landmarker(Protocol):
    def detect_for_video(self, image: object, timestamp_ms: int) -> _LandmarkerResult: ...
    def close(self) -> None: ...


class MediaPipeInference:
    """MediaPipe Tasks video detector, loaded only when a worker starts."""

    def __init__(self, model_path: Path, delegate: str):
        self.mp = importlib.import_module("mediapipe")
        python = importlib.import_module("mediapipe.tasks.python")
        vision = importlib.import_module("mediapipe.tasks.python.vision")
        self.delegate = delegate
        options = vision.PoseLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_path=str(model_path),
                                            delegate=getattr(python.BaseOptions.Delegate, delegate)),
            running_mode=vision.RunningMode.VIDEO, num_poses=2,
            min_pose_detection_confidence=.5, min_pose_presence_confidence=.5,
            min_tracking_confidence=.5, output_segmentation_masks=False)
        self.landmarker = cast(_Landmarker, vision.PoseLandmarker.create_from_options(options))

    def detect(self, rgb: NDArray[np.uint8], timestamp_ms: int) -> _Pose:
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        pose = self.landmarker.detect_for_video(image, timestamp_ms)
        def points(poses: Sequence[Sequence[_Point]]) -> _Landmarks:
            return [[{name: float(getattr(point, name)) for name in ("x", "y", "z", "visibility", "presence")
                      if getattr(point, name, None) is not None} for point in person] for person in poses]
        return {"landmarks": points(pose.pose_landmarks), "worldLandmarks": points(pose.pose_world_landmarks)}

    def close(self) -> None:
        self.landmarker.close()


_KEYPOINTS = {0: "nose", 11: "left_shoulder", 12: "right_shoulder", 15: "left_wrist", 16: "right_wrist"}


def _point(raw: dict[str, float]) -> Point | None:
    x, y = raw.get("x"), raw.get("y")
    visibility, presence = raw.get("visibility", 0.0), raw.get("presence", 1.0)
    if (x is None or y is None or not all(math.isfinite(v) for v in (x, y, visibility, presence))
            or not 0 <= x <= 1 or not 0 <= y <= 1 or min(visibility, presence) < .5):
        return None
    return x, y


def _geometry(pose: list[dict[str, float]]) -> tuple[Box | None, dict[str, Point]]:
    points = [(index, point) for index, raw in enumerate(pose) if (point := _point(raw)) is not None]
    keypoints = {_KEYPOINTS[index]: point for index, point in points if index in _KEYPOINTS}
    # The legacy tracker averaged visible torso x coordinates (or the nose).
    # Keep that exact center even when the torso box is asymmetric or degenerate.
    center = subject_center(pose)
    if center is not None:
        keypoints["torso_center"] = center
    torso = [point for index, point in points if index in TORSO]
    if not torso:
        return None, keypoints
    xs, ys = [point[0] for point in torso], [point[1] for point in torso]
    box: Box = (min(xs), min(ys), max(xs), max(ys))
    return (box if box[0] < box[2] and box[1] < box[3] else None), keypoints


class MediaPipePostureModel:
    """Keep classification, calibration, and local preview data inside the process."""

    name = "mediapipe"
    capabilities: frozenset[Capability] = frozenset({"person_box", "keypoints", "calibration", "frame_context", "preview_landmarks"})

    def __init__(self, *, view: str, inference: PoseInference, classifier: ClassifierLike | None = None):
        self._inference = inference
        self.classifier: ClassifierLike = classifier or cast(ClassifierLike, PostureClassifier(view=view))
        self._timestamp = -1
        self._next_timestamp: int | None = None
        self._camera_moving = False
        self._accept_frame: Callable[[], bool] | None = None
        self._progress: CalibrationStatus = {"status": "needed", "frames": 0, "required": 0}
        self.last_result: PostureResult | None = None
        self.last_inference_ms = 0.0
        self.landmarks: _Landmarks = []

    def set_frame_context(self, *, timestamp_ms: int, camera_moving: bool = False,
                          accept_frame: Callable[[], bool] | None = None) -> None:
        """Pass the capture time and movement state for the next frame only."""
        self._next_timestamp = timestamp_ms
        self._camera_moving = camera_moving
        self._accept_frame = accept_frame

    def predict(self, frame: BGRImage) -> PosturePrediction:
        requested = self._next_timestamp if self._next_timestamp is not None else int(time.monotonic() * 1000)
        self._timestamp = max(self._timestamp + 1, requested)
        moving = self._camera_moving
        accept_frame = self._accept_frame
        self._next_timestamp = None
        self._camera_moving = False
        self._accept_frame = None
        rgb = np.ascontiguousarray(frame[..., ::-1])
        started = time.perf_counter()
        pose = self._inference.detect(rgb, self._timestamp)
        self.last_inference_ms = (time.perf_counter() - started) * 1000
        if accept_frame is not None and not accept_frame():
            raise FrameCancelled()
        self.landmarks = pose["landmarks"]
        people = len(self.landmarks)
        height, width = rgb.shape[:2]
        if moving:
            result: PostureResult = {"posture": "UNKNOWN", "candidate": "UNKNOWN", "personDetected": people > 0,
                "confidence": 0, "geometry": None, "calibration": deepcopy(self._progress), "reason": "camera_moving",
                "subject": {"index": None, "ambiguous": False, "detected": people, "reason": "camera_moving"}}
        else:
            result = self.classifier.update({"landmarks": cast(list[Landmarks], self.landmarks),
                "worldLandmarks": cast(list[Landmarks], pose.get("worldLandmarks", [])), "timestampMs": self._timestamp,
                "width": width, "height": height})
            self._progress = deepcopy(result["calibration"])
        self.last_result = result
        label = result["posture"]
        if label not in get_args(PostureLabel):
            raise ValueError(f"Unknown posture label: {label}")
        subject_record = result.get("subject")
        subject = subject_record.get("index") if subject_record else None
        if subject is None or not 0 <= subject < people:
            subject = choose_subject(self.landmarks)
        box, keypoints = _geometry(self.landmarks[subject]) if subject is not None else (None, {})
        prediction = PosturePrediction(label=cast(PostureLabel, label), confidence=result["confidence"],
            person_detected=result["personDetected"], person_count=people, person_box=box,
            keypoints=keypoints or None, calibrating=self._progress["status"] == "collecting", model=self.name)
        return validate_prediction(prediction, self)

    def preview_landmarks(self) -> list[Landmarks]:
        return cast(list[Landmarks], self.landmarks)

    @property
    def calibration_persistence_available(self) -> bool:
        return all(callable(getattr(self.classifier, method, None))
                   for method in ("load_calibration", "export_calibration"))

    def start_calibration(self) -> None:
        self.classifier.start_calibration()
        self._progress = {"status": "collecting", "frames": 0, "required": 0}

    def calibration_status(self) -> CalibrationStatus:
        return deepcopy(self._progress)

    def set_view(self, view: str) -> None:
        self.classifier.set_view(view)
        self._progress = {"status": "needed", "frames": 0, "required": 0}

    def load_calibration(self, payload: JsonObject) -> None:
        self.classifier.load_calibration(payload)
        self._progress = {"status": "ready", "frames": 0, "required": 0}

    def export_calibration(self) -> CalibrationExport:
        return self.classifier.export_calibration()

    def close(self) -> None:
        self._inference.close()
