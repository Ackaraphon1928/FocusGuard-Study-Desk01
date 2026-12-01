"""FocusGuard adapter for the adapted upper-body posture and phone model."""
from __future__ import annotations

from dataclasses import asdict, fields
import hashlib
import math
from pathlib import Path
from typing import TYPE_CHECKING, cast, get_args

from ..models import JsonObject, PostureLabel
from .contract import BGRImage, Capability, LocalPostureDetails, Point, PosturePrediction
from .desk_geometry import OMNI_MP_INDICES, CanonicalCalibration
from .desk_phone import PhoneEvidenceConfig
if TYPE_CHECKING:
    from .desk_runtime import DeskCameraEngine, DeskPose
from .model import ensure_model
from .posture import TemporalPosture
from .records import CalibrationStatus, Landmarks, Subject
from .subject import select_subject

_ASSETS = {
    "omni_geolifter.onnx": "a42dc1100d470c5d30edee58217c3333214b213cb17e942373e4c03d391b7be2",
    "desk_posture_adapter.npz": "db976d40bf8862d1343e8ae966cb6f79a126eff6565a090432eb1df7dc2b4e1d",
    "yolox_nano_coco.onnx": "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d",
}
_SCHEMA = "focusguard.desk-calibration.v2"
_FIXED_CAMERA_SCHEMA = "focusguard.desk-calibration.v1"


def _engine() -> DeskCameraEngine:
    from .desk_runtime import DeskCameraEngine

    weights = Path(__file__).with_name("desk_weights")
    for name, digest in _ASSETS.items():
        path = weights / name
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Desk model SHA256 mismatch: {path}")
    return DeskCameraEngine(weights, ensure_model(), video=True, phone_evidence=PhoneEvidenceConfig.from_env())


class DeskPostureModel:
    name = "desk_camera"
    capabilities: frozenset[Capability] = frozenset({
        "keypoints", "calibration", "camera_configuration", "frame_observation",
        "motion_suspension", "preview_landmarks", "local_details", "pan_invalidates_calibration",
    })

    def __init__(self, view: str, engine: DeskCameraEngine | None = None) -> None:
        self._engine = engine if engine is not None else _engine()
        self._temporal = TemporalPosture()
        self._pose: DeskPose | None = None
        self._view = view
        self._pan = False
        self._camera_profile = ""
        self.subject: Subject = {"index": None, "ambiguous": False, "detected": 0, "reason": "no_person"}
        self.landmarks: list[Landmarks] = []
        self.candidate: PostureLabel = "UNKNOWN"
        self.phone_detected: bool | None = None
        self._phone_in_hand_agreement: float | None = None

    def preview_landmarks(self) -> list[Landmarks]:
        return self.landmarks

    def local_posture_details(self) -> LocalPostureDetails:
        return LocalPostureDetails(
            self.subject, self.candidate, self.phone_detected, self._phone_in_hand_agreement,
        )

    def configure_camera(self, *, pan: bool, profile: str) -> None:
        self._pan = pan
        self._camera_profile = profile
        self._engine.fixed_camera = not pan

    def observe(self, frame: BGRImage, timestamp_ms: int) -> PosturePrediction:
        height, width = frame.shape[:2]

        def select(candidates: list[DeskPose]) -> DeskPose | None:
            self.landmarks = []
            for pose in candidates:
                points: Landmarks = [{} for _ in range(33)]
                for i, index in enumerate(OMNI_MP_INDICES):
                    points[index] = {"x": float(pose.points[i, 0]), "y": float(pose.points[i, 1]),
                                     "visibility": float(pose.visibility[i])}
                self.landmarks.append(points)
            self.subject = select_subject(self.landmarks, width, height)
            index = self.subject["index"]
            return None if index is None else candidates[index]

        self.landmarks = []
        self.subject = {"index": None, "ambiguous": False, "detected": 0, "reason": "no_person"}
        self._engine.landmarker.select = select
        try:
            self._pose = self._engine.landmarker.detect(frame, timestamp_ms)
        finally:
            self._engine.landmarker.select = None
        points: dict[str, Point] = {}
        if self._pose is not None:
            for name, index in (("left_shoulder", 7), ("right_shoulder", 8),
                                ("left_wrist", 11), ("right_wrist", 12)):
                if self._pose.visibility[index] >= .6:
                    x, y = map(float, self._pose.points[index])
                    points[name] = (x, y)
            if "left_shoulder" in points and "right_shoulder" in points:
                center = self._pose.points[7:9].mean(axis=0)
                points["torso_center"] = (float(center[0]), float(center[1]))
        people = self.subject["detected"]
        return PosturePrediction("UNKNOWN" if people else "NO_PERSON", 0.0, people > 0, people, None,
                                 points or None, self.calibration_status()["status"] == "collecting", self.name)

    def predict_still(self, frame: BGRImage, observation: PosturePrediction, timestamp_ms: int) -> PosturePrediction:
        if self._pose is None or max(self._pose.visibility[7:9]) < .4:
            self._drop_temporal()  # one unreliable frame keeps the calibration samples collected so far
            self.candidate = observation.label
            return observation
        output = self._engine.predict_pose(frame, self._pose)
        score = output.probs.get(output.posture, 0.0)
        candidate = output.posture
        if candidate not in get_args(PostureLabel) or not math.isfinite(score) or score < .55:
            candidate = "UNKNOWN"
        self.candidate = cast(PostureLabel, candidate)
        self.phone_detected = output.label == "PHONE"
        self._phone_in_hand_agreement = output.phone_in_hand_agreement
        progress = self.calibration_status()
        # Like the research demo, the adapter classifies before calibration (zero-cal) and while it
        # collects; a finished calibration only adds the neutral-relative features.
        label = cast(PostureLabel, self._temporal.update(candidate, timestamp_ms))
        return PosturePrediction(label, output.probs.get(label, 0.0), True, observation.person_count, None,
                                 observation.keypoints, progress["status"] == "collecting", self.name)

    def predict(self, frame: BGRImage) -> PosturePrediction:
        import time
        timestamp = time.monotonic_ns() // 1_000_000
        return self.predict_still(frame, self.observe(frame, timestamp), timestamp)

    def suspend(self) -> None:
        """Pause capture-dependent state during camera motion and settling."""
        if self.calibration_status()["status"] == "collecting":
            self._engine.reset_calibration()
        self._drop_temporal()

    def invalidate_pan_calibration(self) -> None:
        if self.calibration_status()["status"] == "ready":
            self._engine.clear_calibration()
        self.suspend()

    def _drop_temporal(self) -> None:
        self._temporal.reset()
        self._engine.reset_temporal()
        self.candidate = "UNKNOWN"
        self.phone_detected = None
        self._phone_in_hand_agreement = None

    def set_view(self, view: str) -> None:
        self._view = view
        self._engine.clear_calibration()
        self._drop_temporal()

    def start_calibration(self) -> None:
        self._engine.reset_calibration()
        self._drop_temporal()

    def calibration_status(self) -> CalibrationStatus:
        status, frames, required = self._engine.calibration_progress
        return {"status": status, "frames": frames, "required": required}

    def export_calibration(self) -> JsonObject:
        if self._engine.calibration is None:
            raise ValueError("Calibrate upright before saving the desk model baseline.")
        return {"schema": _SCHEMA, "view": self._view,
                "profile": self._camera_profile, "adapter": _ASSETS["desk_posture_adapter.npz"],
                "baseline": asdict(self._engine.calibration)}

    def load_calibration(self, payload: JsonObject) -> None:
        schema = payload.get("schema")
        # A fixed-camera record is only valid while the camera is fixed (pan tracking off).
        legacy_fixed_camera = schema == _FIXED_CAMERA_SCHEMA and payload.get("pan") is False and not self._pan
        if (schema != _SCHEMA and not legacy_fixed_camera) or (
            payload.get("view"), payload.get("profile"), payload.get("adapter"),
        ) != (self._view, self._camera_profile, _ASSETS["desk_posture_adapter.npz"]):
            raise ValueError("Desk model or camera profile changed. Calibrate upright again.")
        raw = payload.get("baseline")
        expected = {f.name for f in fields(CanonicalCalibration)}
        if not isinstance(raw, dict) or raw.keys() != expected:
            raise ValueError("Invalid desk calibration fields.")
        baseline = cast(dict[str, object], raw)
        values: dict[str, float] = {}
        for key in expected:
            value = baseline[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Desk calibration contains a non-finite value.")
            values[key] = float(value)
        if values["deyawed_body_scale"] <= 0:
            raise ValueError("Invalid desk calibration scale.")
        self._engine.clear_calibration()
        self._engine.calibration = CanonicalCalibration(**values)
        self._drop_temporal()

    def close(self) -> None:
        self._engine.close()
