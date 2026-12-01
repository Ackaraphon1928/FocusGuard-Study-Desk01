"""One local camera/inference owner. Frames stay in memory on this machine."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
import importlib
import logging
import math
import os
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Condition, Event, RLock, Thread, current_thread
import time
from typing import Protocol, TypeAlias, TypedDict, cast

import numpy as np
from numpy.typing import NDArray

from .._narrow import json_object
from ..config import configured_path, posture_model_name
from ..models import JsonObject
from ..hardware.camera.opencv import OpenCVCameraSource
from ..hardware.camera.picamera import PiCameraSource
from ..hardware.factory import camera_settings
from ..hardware.interfaces import FrameSource, PanServo
from .model import ensure_model
from .contract import (
    BGRImage, CalibratablePostureModel, CameraConfiguredPostureModel, Capability, FrameCancelled,
    FrameContextPostureModel, FrameObservingPostureModel, LocalPostureDetailsModel, MotionSuspendingPostureModel,
    PanCalibrationPostureModel,
    PostureModel, PosturePrediction, PreviewLandmarksModel, validate_model_capabilities, validate_prediction,
)
from .mediapipe_model import MediaPipePostureModel
from .models_registry import build_posture_model
from .calibration import CalibrationPersistence, load_calibration, save_calibration
from .pan_subject import prediction_center_x, tracking_error
from .posture import PostureClassifier
from .records import CalibrationExport, CalibrationStatus, ClassifierLike, PostureResult
from .subject import subject_ambiguous
from .browser_frames import decode_jpeg, validate_jpeg
from .tracker import PanTracker, TrackerOutput
from .preview_skeleton import draw_omni_skeleton, omni_from_landmarks


logger = logging.getLogger("focusguard.vision")
_MAX_READ_MISSES = 10  # consecutive empty reads before the camera counts as disconnected

Landmarks: TypeAlias = list[list[dict[str, float]]]
RGBFrame: TypeAlias = NDArray[np.uint8]


_DESK_FRAME_MAX_AGE_S = 3.0  # a frame older than this is not "the desk right now"
_LUMA_WEIGHTS = np.array((0.299, 0.587, 0.114))


@dataclass(frozen=True)
class DeskFrame:
    """The newest camera frame with its posture prediction, for a ParentSense desk check.

    RAM only and replaced every frame: nothing here is stored, logged or sent. ``image`` is
    excluded from ``repr`` so a stray log line cannot dump pixels.
    """

    image: BGRImage = field(repr=False)
    prediction: PosturePrediction
    captured: float  # time.monotonic() seconds
    luma: float  # mean brightness, 0 (black) to 255
    phone_in_hand_agreement: float | None = None


def _mean_luma(rgb: RGBFrame) -> float:
    sample = rgb[::8, ::8].reshape(-1, 3)
    return float(sample.mean(axis=0) @ _LUMA_WEIGHTS) if sample.size else 0.0


class PoseLandmarks(TypedDict):
    landmarks: Landmarks
    worldLandmarks: Landmarks


class PoseInference(Protocol):
    def detect(self, rgb: RGBFrame, timestamp_ms: int) -> PoseLandmarks: ...

    def close(self) -> None: ...


CameraFactory: TypeAlias = Callable[[int, str], FrameSource]
InferenceFactory: TypeAlias = Callable[[Path, str], PoseInference]
ModelFactory: TypeAlias = Callable[[str, str, str], PostureModel]


def _valid_camera_index(value: object) -> bool:
    """Callers outside the type system (HTTP) are validated at runtime."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 16


def _positive_finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _section(record: Mapping[str, object], key: str) -> JsonObject:
    """A nested result dict, or an empty one when it is absent or null."""
    value = json_object(record.get(key))
    return value if value is not None else {}


def _new_classifier(view: str) -> ClassifierLike:
    return cast(ClassifierLike, PostureClassifier(view=view))


def _calibration_persistence(model: PostureModel) -> CalibrationPersistence | None:
    if "calibration" not in model.capabilities:
        return None
    if not getattr(model, "calibration_persistence_available", True):
        return None
    if not all(callable(getattr(model, method, None)) for method in ("load_calibration", "export_calibration")):
        return None
    return cast(CalibrationPersistence, model)


def unavailable_metadata() -> JsonObject:
    return {"person_detected": False, "posture": "UNKNOWN", "confidence": 0.0,
            "fps": 0.0, "vision_available": False, "inference_ms": 0.0, "ambiguous_people": False}


def _bounded(value: object, maximum: float) -> float:
    try:
        number = float(cast(float, value))
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(maximum, number)) if math.isfinite(number) else 0.0


def observation_metadata(observation: JsonObject, extras: JsonObject | None = None) -> JsonObject:
    result = _section(observation, "result")
    people = observation.get("people")
    ambiguous = bool(subject_ambiguous(result, people if isinstance(people, int) else 0))
    # Zero-cal: a confident label counts before calibration too; the model's own floor guards low confidence.
    reliable = not ambiguous and result["posture"] not in ("UNKNOWN", "NO_PERSON")
    return {"person_detected": bool(result["personDetected"]), "posture": result["posture"],
            "confidence": _bounded(result["confidence"], 1) if reliable else 0.0,
            "fps": _bounded(observation["fps"], 240), "vision_available": True,
            "inference_ms": _bounded(observation["inferenceMs"], 60000),
            "ambiguous_people": ambiguous, **(extras or {})}


def _camera_factory(index: int, profile: str) -> FrameSource:
    """The Pi camera for the `pi` profile; every other profile uses OpenCV (USB/laptop)."""
    settings = camera_settings(os.environ)
    if profile == "pi":
        return PiCameraSource(width=settings.width, height=settings.height, rotate=settings.rotate,
                              full_fov=settings.full_fov, sensor_mode=settings.sensor_mode)
    cv2 = importlib.import_module("cv2")
    capture = cv2.VideoCapture(index)
    try:
        if not capture.isOpened():
            raise OSError(f"Camera {index} could not be opened. Check the index, OS permission and other apps using it.")
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return OpenCVCameraSource(index, settings.width, settings.height, capture=capture, rotate=settings.rotate)
    except BaseException:
        capture.release()
        raise


def _bgr_to_rgb(frame: NDArray[np.uint8]) -> RGBFrame:
    return np.ascontiguousarray(frame[..., ::-1])


def _render_preview(rgb: RGBFrame, landmarks: Landmarks, posture: str, fps: float) -> bytes:
    cv2 = importlib.import_module("cv2")
    rendered = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    color = (100, 220, 100) if posture == "GOOD" else (0, 180, 255)
    for pose in landmarks:
        draw_omni_skeleton(rendered, *omni_from_landmarks(pose))
    cv2.putText(rendered, f"{posture} | {fps:.1f} FPS", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, .65, color, 2)
    success, jpeg = cv2.imencode(".jpg", rendered, [cv2.IMWRITE_JPEG_QUALITY, 75])
    if not success:
        raise RuntimeError("Could not encode camera preview.")
    return cast(bytes, jpeg.tobytes())


def _moving_result(calibration: CalibrationStatus, people: int, *, person_detected: bool | None = None) -> PostureResult:
    """Posture is unknown while the camera moves; the calibration progress is kept."""
    people = int(people)
    return {"posture": "UNKNOWN", "candidate": "UNKNOWN", "personDetected": people > 0 if person_detected is None else person_detected, "confidence": 0,
            "geometry": None, "calibration": calibration, "reason": "camera_moving",
            "subject": {"index": None, "ambiguous": False, "detected": people, "reason": "camera_moving"}}


def _model_result(prediction: PosturePrediction, progress: CalibrationStatus) -> PostureResult:
    """Represent a model's contract result in the existing local UI format."""
    ambiguous = int(prediction.person_count) > 1
    return {"posture": prediction.label, "candidate": prediction.label,
            "personDetected": prediction.person_detected, "confidence": float(prediction.confidence),
            "geometry": None, "calibration": progress, "reason": "multiple_people" if ambiguous else "model_prediction",
            "subject": {"index": None, "ambiguous": ambiguous, "detected": int(prediction.person_count),
                        "reason": "multiple_people" if ambiguous else "model_prediction"}}


def _apply_servo(servo: PanServo | None, output: TrackerOutput) -> bool:
    """Send the tracker's command; ``True`` when a servo command was issued without error."""
    if servo is None:
        return False
    try:
        if output.action == "pulse":
            servo.pulse(output.speed, output.seconds)
        elif output.action == "brake":
            servo.brake()
        elif output.action == "release":
            servo.release()
    except Exception:
        logger.warning("Pan servo command %s failed", output.action, exc_info=True)
        return False
    return True


class LocalVisionService:
    """Thread-safe controls; camera, inference and classifier remain on one thread.

    Dependency factories are lazy and injectable. Constructing this object opens
    no camera, imports no native CV dependencies, and downloads nothing.
    """
    def __init__(self, on_metadata: Callable[[JsonObject], None], on_unavailable: Callable[[], None] | None = None,
                 *, camera_factory: CameraFactory | None = None, inference_factory: InferenceFactory | None = None,
                 profile: str = "laptop", tracker: PanTracker | None = None, servo: PanServo | None = None,
                 model_factory: ModelFactory | None = None, keep_desk: bool = False):
        self._keep_desk = keep_desk  # hold the newest frame for ParentSense desk checks; off otherwise
        self._on_metadata = on_metadata
        self._on_unavailable = on_unavailable
        self._camera_factory: CameraFactory = camera_factory or _camera_factory
        self._inference_factory = inference_factory
        self._model_factory = model_factory
        self._capabilities: frozenset[Capability] | None = None
        self._profile = profile
        self._tracker = tracker
        self._servo = servo
        self._lock = RLock()
        self._frame_condition = Condition(self._lock)
        self._stop = Event()
        self._commands: SimpleQueue[tuple[str, str | None]] = SimpleQueue()
        self._generation = 0
        self._session_identity = 0
        self._thread: Thread | None = None
        self._preview = False
        self._jpeg: bytes | None = None
        self._desk: DeskFrame | None = None
        self._pan_held_after: float | None = None
        # A restoration payload (JsonObject) or the classifier's own export.
        self._calibration: JsonObject | CalibrationExport | None = None
        self._browser_sequence = 0
        self._browser_pending: tuple[int, bytes, tuple[int, int]] | None = None
        self._browser_active: int | None = None
        self._browser_completed: tuple[int, JsonObject | Exception] | None = None
        self._state: JsonObject = {"status": "idle", "error": None, "message": "Start the backend camera to begin local processing.",
                       "delegate": None, "cameraIndex": 0, "view": "front", "observation": None,
                       "fps": 0.0, "inferenceMs": 0.0, "frames": 0, "updatedAt": None,
                       "previewEnabled": False, "inputMode": "python_backend",
                       "trackerState": None, "cameraMoving": False}

    def snapshot(self) -> JsonObject:
        with self._lock:
            return deepcopy(self._state)

    def _update(self, **changes: object) -> None:
        with self._lock:
            self._state.update(changes)
            self._frame_condition.notify_all()

    def capture_state(self) -> JsonObject:
        """Private handoff profile; numeric calibration is never part of HTTP state."""
        with self._lock:
            return {key: deepcopy(self._state[key]) for key in (
                "cameraIndex", "view", "previewEnabled", "status", "inputMode")
            } | {"calibration": deepcopy(self._calibration)}

    def latest_desk(self) -> DeskFrame | None:
        """The newest frame and prediction, or ``None`` when the camera is not delivering."""
        with self._lock:
            desk = self._desk
        if desk is None or time.monotonic() - desk.captured > _DESK_FRAME_MAX_AGE_S:
            return None
        return desk

    def hold_pan(self) -> None:
        """Stop tracking at the current angle and wait for a fresh, settled frame."""
        with self._lock:
            settle = 0.0
            if self._tracker is not None and self._servo is not None:
                self._servo.brake()
                self._tracker.reset()
                settle = self._tracker.config.settle_s
            self._pan_held_after = time.monotonic() + settle
            self.set_preview(False)

    def release_pan(self) -> None:
        with self._lock:
            self._pan_held_after = None

    def held_pan_frame(self) -> BGRImage | None:
        with self._lock:
            after = self._pan_held_after
            if after is None or self._state["inputMode"] != "python_backend":
                return None
            desk = self.latest_desk()
            if desk is None or desk.captured < after:
                return None
            return desk.image

    def _track_pan(
        self, tracker: PanTracker, servo: PanServo | None, error: float | None, captured: float,
        now: float | None = None, *, after_pulse: Callable[[], None] | None = None,
    ) -> TrackerOutput:
        """Update the tracker and the servo, unless a hand-in holds the pan.

        ``captured`` is the frame time, compared with the hold; the tracker is given ``now`` when the
        caller has its own clock reading (the observer path), else ``captured``.
        """
        with self._lock:
            if self._pan_held_after is not None:
                moving = captured < self._pan_held_after
                return TrackerOutput("SETTLING" if moving else "IDLE", "none", camera_moving=moving)
            output = tracker.update(error, captured if now is None else now)
            applied = _apply_servo(servo, output)
            # Still under the lock, so no frame is classified before the hook runs; a failed pulse never moved the camera.
            if applied and output.action == "pulse" and after_pulse is not None:
                after_pulse()
            return output

    def latest_luma(self) -> float | None:
        """Mean brightness of the newest frame; ``None`` when there is none (never 0 for "no reading")."""
        desk = self.latest_desk()
        return None if desk is None else desk.luma

    def session_identity(self) -> int:
        """Private worker identity for binding a queued transport call to its lease."""
        with self._lock:
            return self._session_identity

    def start(self, camera_index: int = 0, view: str = "front", *, calibration: JsonObject | None = None,
              restore_persisted: bool = True) -> JsonObject:
        return self._start(camera_index, view, "python_backend", calibration, restore_persisted)

    def start_browser(self, view: str = "front") -> JsonObject:
        """Use browser JPEG input with the same local Python inference worker."""
        return self._start(0, view, "pc_camera", None, False)

    def restore_idle(self, profile: JsonObject) -> JsonObject:
        """Restore an inactive native selection without opening a camera/model."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("The previous camera worker is still active.")
            view, index = profile.get("view", "front"), profile.get("cameraIndex", 0)
            if view not in ("front", "side") or isinstance(index, bool) or not isinstance(index, int) or not 0 <= index <= 16:
                raise ValueError("Invalid native camera profile.")
            saved = profile.get("calibration")
            if saved is not None and not isinstance(saved, dict):
                raise ValueError("Invalid native camera profile.")
            calibration = deepcopy(cast(JsonObject, saved)) if saved is not None else None
            if calibration is not None and self._model_factory is None and self._inference_factory is not None:
                _new_classifier(view).load_calibration(calibration)
            self._calibration = calibration
            self._preview = bool(profile.get("previewEnabled", False))
            self._jpeg = None
            self._state.update(status="idle" if profile.get("status") == "idle" else "stopped", error=None,
                               message="Python backend camera selected. Start it to resume local processing.",
                               inputMode="python_backend", cameraIndex=index, view=view, delegate=None,
                               previewEnabled=self._preview, observation=None, fps=0.0, inferenceMs=0.0,
                               frames=0, updatedAt=None)
            return deepcopy(self._state)

    def _start(self, camera_index: int, view: str, input_mode: str, calibration: JsonObject | None,
               restore_persisted: bool) -> JsonObject:
        if not _valid_camera_index(camera_index):
            raise ValueError("camera_index must be an integer between 0 and 16.")
        if view not in ("front", "side"):
            raise ValueError("view must be front or side.")
        delegate = os.getenv("VISION_DELEGATE", "cpu").lower()
        if delegate not in ("cpu", "gpu", "auto"):
            raise ValueError("VISION_DELEGATE must be cpu, gpu or auto.")
        if calibration is not None and self._model_factory is None and self._inference_factory is not None:
            # Validate a private restoration payload before starting a worker.
            _new_classifier(view).load_calibration(deepcopy(calibration))
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if (self._state["status"] in ("loading", "running") and camera_index == self._state["cameraIndex"]
                        and view == self._state["view"] and input_mode == self._state["inputMode"]):
                    return deepcopy(self._state)
                raise RuntimeError("The previous camera worker is still active. Stop it before changing its configuration.")
            self._stop = Event()
            self._commands = SimpleQueue[tuple[str, str | None]]()
            self._generation = 0
            self._capabilities = None
            self._session_identity += 1
            self._jpeg = None
            self._desk = None
            self._calibration = deepcopy(calibration)
            self._browser_pending = self._browser_active = self._browser_completed = None
            if input_mode == "pc_camera":
                self._preview = False
            self._state.update(status="loading", error=None, message="Opening the camera and loading the local pose model.",
                               delegate=None, cameraIndex=camera_index, view=view, observation=None,
                               fps=0.0, inferenceMs=0.0, frames=0, updatedAt=None, inputMode=input_mode,
                               previewEnabled=self._preview)
            self._thread = Thread(target=self._run, args=(camera_index, view, delegate, input_mode,
                                  deepcopy(calibration), restore_persisted), name="focusguard-vision", daemon=True)
            self._thread.start()
            return deepcopy(self._state)

    def stop(self) -> JsonObject:
        with self._lock:
            worker = self._thread
            self._stop.set()
            self._jpeg = None
            self._desk = None
            self._browser_pending = None
            self._frame_condition.notify_all()
        if worker is not None and worker is not current_thread():
            worker.join(timeout=3)
        with self._lock:
            if worker is not None and worker.is_alive():
                self._state.update(status="error", error="Camera worker is still stopping; a second camera will not be opened.",
                                   message="Waiting for the camera driver to return.", observation=None, fps=0.0)
            elif self._state["status"] != "error":
                self._state.update(status="stopped", message="Camera stopped. No simulated vision was selected.", observation=None, fps=0.0)
            return deepcopy(self._state)

    def close(self) -> JsonObject:
        return self.stop()

    def calibrate(self) -> JsonObject:
        with self._lock:
            if self._state["status"] != "running":
                raise RuntimeError("Start the camera before calibration.")
            if self._capabilities is not None and "calibration" not in self._capabilities:
                raise RuntimeError("The selected posture model does not support calibration.")
            self._commands.put(("calibrate", None))
            self._generation += 1
            self._calibration = None
            self._frame_condition.notify_all()
            self._state.update(observation=None, message="Hold a neutral upright posture while calibration collects samples.")
            return deepcopy(self._state)

    def set_view(self, view: str) -> JsonObject:
        if view not in ("front", "side"):
            raise ValueError("view must be front or side.")
        with self._lock:
            if self._state["view"] != view:
                self._commands.put(("view", view))
                self._generation += 1
                self._calibration = None
                self._frame_condition.notify_all()
                self._state.update(view=view, observation=None, message="Camera view changed; calibrate again in a neutral posture.")
            return deepcopy(self._state)

    def set_preview(self, enabled: bool):
        with self._lock:
            self._preview = bool(enabled)
            self._state["previewEnabled"] = self._preview
            if not enabled:
                self._jpeg = None
            return deepcopy(self._state)

    def preview_jpeg(self) -> bytes | None:
        with self._lock:
            return self._jpeg if self._preview else None

    def process_browser_frame(self, jpeg: bytes, timeout: float = 8, *, expected_session: int | None = None) -> JsonObject:
        """Validate, enqueue one bounded frame and wait for its inference result.

        WebSocket handlers call this through ``asyncio.to_thread``. A second
        frame is rejected until the previous one completes, keeping latency and
        memory bounded rather than accumulating stale camera images.
        """
        if not _positive_finite(timeout):
            raise ValueError("Frame timeout must be a positive number.")
        dimensions = validate_jpeg(jpeg)
        deadline = time.monotonic() + timeout
        with self._frame_condition:
            if expected_session is not None and expected_session != self._session_identity:
                raise RuntimeError("PC camera session is no longer active.")
            if self._state["inputMode"] != "pc_camera" or self._stop.is_set():
                raise RuntimeError("PC camera processing is not running.")
            stop = self._stop
            if self._state["status"] == "loading":
                ready = self._frame_condition.wait_for(lambda: stop.is_set() or self._state["status"] != "loading", timeout)
                if not ready:
                    raise TimeoutError("PC camera model initialization did not complete before the frame deadline.")
            if expected_session is not None and expected_session != self._session_identity:
                raise RuntimeError("PC camera session is no longer active.")
            if self._state["status"] != "running" or stop.is_set():
                raise RuntimeError("PC camera processing is not running.")
            if self._browser_active is not None:
                raise RuntimeError("The previous PC camera frame is still processing.")
            self._browser_sequence += 1
            sequence = self._browser_sequence
            self._browser_pending = (sequence, jpeg, dimensions)
            self._browser_active = sequence
            self._frame_condition.notify_all()
            completed = self._frame_condition.wait_for(
                lambda: stop.is_set() or self._state["status"] != "running"
                or (self._browser_completed is not None and self._browser_completed[0] == sequence), max(0, deadline - time.monotonic()))
            if stop.is_set() or self._state["status"] != "running":
                raise RuntimeError("PC camera processing stopped before this frame completed.")
            if not completed:
                self._drop_pending_frame(sequence)
                raise TimeoutError("PC camera inference did not complete before the frame deadline.")
            result = self._browser_outcome(sequence)
            if isinstance(result, Exception):
                raise result
            return deepcopy(result or {})

    def _browser_outcome(self, sequence: int) -> JsonObject | Exception | None:
        completed = self._browser_completed
        return completed[1] if completed is not None and completed[0] == sequence else None

    def _drop_pending_frame(self, sequence: int) -> None:
        pending = self._browser_pending
        if pending is not None and pending[0] == sequence:
            self._browser_pending = self._browser_active = None

    def _take_browser_frame(self) -> tuple[int, bytes, tuple[int, int]] | None:
        with self._frame_condition:
            self._frame_condition.wait_for(lambda: self._stop.is_set() or self._browser_pending is not None
                                           or not self._commands.empty())
            if self._stop.is_set() or not self._commands.empty():
                return None
            pending = self._browser_pending
            self._browser_pending = None
            return pending

    def _complete_browser_frame(self, sequence: int) -> None:
        with self._frame_condition:
            if not self._stop.is_set():
                self._browser_completed = (sequence, deepcopy(self._state))
            if self._browser_active == sequence:
                self._browser_active = None
            self._frame_condition.notify_all()

    def _reject_browser_frame(self, sequence: int, error: ValueError) -> None:
        with self._frame_condition:
            self._browser_completed = (sequence, error)
            if self._browser_active == sequence:
                self._browser_active = None
            self._frame_condition.notify_all()

    def _notify_unavailable(self) -> None:
        try:
            if self._on_unavailable is not None:
                self._on_unavailable()
            else:
                self._on_metadata(unavailable_metadata())
        except Exception:
            logger.exception("Could not publish unavailable camera metadata")

    def _run(self, index: int, view: str, requested_delegate: str, input_mode: str = "python_backend",
             calibration: JsonObject | None = None, restore_persisted: bool = True) -> None:
        camera: FrameSource | None = None
        inference: PoseInference | None = None
        posture_model: PostureModel | None = None
        failed = False
        # Only the native path tracks; browser frames never move the camera.
        tracker = self._tracker if input_mode == "python_backend" else None
        servo = self._servo if tracker is not None else None
        try:
            # CPU is explicit/default. Native GPU availability depends on the
            # installed Tasks build and graphics driver, including on Pi 5.
            delegate = "CPU" if requested_delegate == "cpu" else "GPU"
            fallback_reason = ""
            name = posture_model_name()
            classifier: ClassifierLike | None = None
            model_path: Path | None = None
            if self._model_factory is None and self._inference_factory is not None:
                model_path = ensure_model()
                if self._stop.is_set():
                    return

            def construct_model(actual_delegate: str) -> PostureModel:
                nonlocal inference, classifier
                if model_path is not None and self._inference_factory is not None:
                    inference = self._inference_factory(model_path, actual_delegate)
                    classifier = _new_classifier(view)
                    return MediaPipePostureModel(view=view, inference=inference, classifier=classifier)
                if self._model_factory is not None:
                    return self._model_factory(name, view, actual_delegate)
                return build_posture_model(name, view=view, delegate=actual_delegate)

            try:
                posture_model = construct_model(delegate)
            except Exception as error:
                if delegate != "GPU":
                    raise
                if inference is not None:
                    inference.close()
                    inference = None
                if self._stop.is_set():
                    return
                fallback_reason = f"GPU initialization unavailable ({type(error).__name__}: {error}); using CPU."
                logger.warning("%s", fallback_reason)
                delegate = "CPU"
                posture_model = construct_model(delegate)
            if self._stop.is_set():
                return
            with self._lock:
                self._capabilities = posture_model.capabilities
            if tracker is not None and not ({"person_box", "keypoints"} & posture_model.capabilities):
                logger.info("pan tracking off: posture model %s has no person_box or keypoints", posture_model.name)
                tracker = None
                servo = None
            def configure_model(model: PostureModel, *, pan: bool) -> None:
                validate_model_capabilities(model)
                if "camera_configuration" in model.capabilities:
                    settings = camera_settings(os.environ)
                    cast(CameraConfiguredPostureModel, model).configure_camera(
                        pan=pan, profile=f"{self._profile}:{input_mode}:{index}:{settings}")

            configure_model(posture_model, pan=tracker is not None)
            if self._stop.is_set():
                return
            if input_mode == "python_backend":
                camera = self._camera_factory(index, self._profile)
            if self._stop.is_set():
                return
            calibration_file = configured_path("CALIBRATION_FILE") if input_mode == "python_backend" else None
            previous_calibration_status = "needed"
            persistence = _calibration_persistence(posture_model)
            if persistence is not None and calibration is not None:
                try:
                    persistence.load_calibration(calibration)
                    previous_calibration_status = "ready"
                except (ValueError, TypeError, KeyError) as error:
                    logger.warning("Camera profile calibration could not be restored: %s", error)
                    with self._lock:
                        self._calibration = None
            elif persistence is not None and calibration_file and restore_persisted:
                try:
                    load_calibration(persistence, calibration_file)
                    previous_calibration_status = "ready"
                    logger.info("Calibration restored view=%s path=%s; keep the camera/person setup unchanged", view, calibration_file)
                except (OSError, ValueError, TypeError, KeyError) as error:
                    logger.warning("Calibration not restored view=%s path=%s detail=%s; explicit upright calibration is required", view, calibration_file, error)
            if persistence is not None and previous_calibration_status == "ready":
                with self._lock:
                    self._calibration = persistence.export_calibration()
            active_calibration = deepcopy(self._calibration)
            active_view = view
            times: deque[float] = deque(maxlen=60)
            timestamp = -1
            last_publish = last_log = 0.0
            previous_transition: tuple[object, ...] | None = None
            misses = 0
            last_output = TrackerOutput("IDLE", "none")
            physical_settle_until: float = 0.0
            last_calibration: CalibrationStatus | None = None  # progress to keep reporting while the camera moves

            def invalidate_pan_calibration() -> None:
                nonlocal active_calibration, last_calibration
                if active_calibration is None and self._calibration is None and \
                        cast(CalibratablePostureModel, posture_model).calibration_status()["status"] != "ready":
                    return  # no baseline to drop: skip the filesystem work
                # Retire the persisted baseline right after the pulse, under the same lock and before any
                # further frame, so a restart cannot restore geometry for the camera's previous position.
                if calibration_file is not None:
                    try:
                        calibration_file.unlink(missing_ok=True)
                    except OSError as error:
                        logger.warning("Calibration file could not be removed path=%s detail=%s; the in-memory baseline is still dropped", calibration_file, error)
                cast(PanCalibrationPostureModel, posture_model).invalidate_pan_calibration()
                self._calibration = active_calibration = last_calibration = None

            calibration_message = ("This posture model does not provide calibration." if "calibration" not in posture_model.capabilities
                                   else "Saved upright calibration restored for this view." if previous_calibration_status == "ready"
                                   else "Calibrate while sitting upright.")
            self._update(status="running", delegate=delegate,
                         message=" ".join(filter(None, (fallback_reason, f"Local Python camera processing on {delegate}.", calibration_message))))
            logger.info("Camera started input_mode=%s index=%s profile=%s requested_delegate=%s actual_delegate=%s view=%s tracking=%s",
                        input_mode, index, "browser_jpeg" if input_mode == "pc_camera" else self._profile, requested_delegate, delegate, view,
                        tracker is not None)
            while not self._stop.is_set():
                with self._lock:
                    commands: list[tuple[str, str | None]] = []
                    while True:
                        try:
                            commands.append(self._commands.get_nowait())
                        except Empty:
                            break
                    generation = self._generation
                for command, value in commands:
                    if command == "calibrate":
                        if "calibration" in posture_model.capabilities:
                            cast(CalibratablePostureModel, posture_model).start_calibration()
                        active_calibration = None
                        previous_calibration_status = "collecting"
                        logger.info("Calibration requested view=%s", self.snapshot()["view"])
                    elif command == "view" and value is not None:
                        change_view = getattr(posture_model, "set_view", None)
                        if callable(change_view):
                            change_view(value)
                        else:
                            # The core contract has no view-control method. Rebuild
                            # such models with the selected view on their owner thread.
                            try:
                                replacement = (self._model_factory(name, value, delegate) if self._model_factory is not None
                                               else build_posture_model(name, view=value, delegate=delegate))
                                try:
                                    has_geometry = bool({"person_box", "keypoints"} & replacement.capabilities)
                                    configure_model(replacement, pan=input_mode == "python_backend"
                                                    and self._tracker is not None and has_geometry)
                                except Exception:
                                    replacement.close()
                                    raise
                            except Exception as error:
                                logger.exception("Could not change posture model view to %s", value)
                                with self._lock:
                                    if self._state["view"] == value:
                                        self._state.update(view=active_view, message=f"Could not change camera view: {error}")
                                        self._calibration = deepcopy(active_calibration)
                                continue
                            old_model = posture_model
                            posture_model = replacement
                            try:
                                old_model.close()
                            except Exception:
                                logger.exception("Could not close previous posture model")
                            if tracker is not None:
                                if servo is not None:
                                    servo.release()
                                tracker.reset()
                            persistence = _calibration_persistence(posture_model)
                            with self._lock:
                                self._capabilities = posture_model.capabilities
                            has_geometry = bool({"person_box", "keypoints"} & posture_model.capabilities)
                            tracker = self._tracker if input_mode == "python_backend" and has_geometry else None
                            servo = self._servo if tracker is not None else None
                            if self._tracker is not None and input_mode == "python_backend" and not has_geometry:
                                logger.info("pan tracking off: posture model %s has no person_box or keypoints", posture_model.name)
                            last_output = TrackerOutput("IDLE", "none")
                            self._update(trackerState=None, cameraMoving=False)
                        active_view = value
                        active_calibration = None
                        previous_calibration_status = "needed"
                        logger.info("Camera view changed view=%s; calibration reset", value)
                    last_calibration = None
                    self._notify_unavailable()
                sequence = None
                lux: float | None = None
                if input_mode == "pc_camera":
                    pending = self._take_browser_frame()
                    if pending is None:
                        continue
                    sequence, jpeg, dimensions = pending
                    try:
                        # decode_jpeg yields OpenCV BGR; inference takes RGB.
                        rgb = _bgr_to_rgb(decode_jpeg(jpeg, dimensions))
                    except ValueError as error:
                        self._reject_browser_frame(sequence, error)
                        continue
                    captured = time.monotonic()
                else:
                    if camera is None:
                        raise RuntimeError("The camera was not opened.")
                    frame = camera.read()
                    if frame is None:
                        misses += 1
                        if misses >= _MAX_READ_MISSES:
                            detail = getattr(camera, "last_error", None)
                            suffix = f" Last error: {detail}" if isinstance(detail, str) and detail else ""
                            raise OSError(
                                "Camera frame read failed or the camera was disconnected. "
                                f"Stop other camera apps and restart the camera.{suffix}"
                            )
                        continue
                    misses = 0
                    rgb, captured, lux = frame.image, frame.captured_at, frame.lux_estimate
                if self._stop.is_set():
                    break
                timestamp = max(timestamp + 1, int(captured * 1000))
                already_moving = False
                if tracker is not None and (
                    last_output.camera_moving or captured < physical_settle_until
                    or (servo is not None and servo.busy_until > captured)
                ):
                    already_moving = True

                def accept_frame() -> bool:
                    with self._lock:
                        return not self._stop.is_set() and generation == self._generation

                capabilities = posture_model.capabilities
                contextual = (cast(FrameContextPostureModel, posture_model)
                              if "frame_context" in capabilities else None)
                observer = (cast(FrameObservingPostureModel, posture_model)
                            if "frame_observation" in capabilities else None)
                if contextual is not None:
                    contextual.set_frame_context(timestamp_ms=timestamp, camera_moving=already_moving,
                                                 accept_frame=accept_frame)
                started = time.perf_counter()
                try:
                    bgr = np.ascontiguousarray(rgb[..., ::-1])
                    prediction = validate_prediction(
                        observer.observe(bgr, timestamp) if observer is not None else posture_model.predict(bgr),
                        posture_model,
                    )
                except FrameCancelled:
                    if sequence is not None:
                        self._complete_browser_frame(sequence)
                    continue
                except (ValueError, TypeError) as error:
                    logger.warning("Dropping invalid posture frame: %s", error)
                    if sequence is not None:
                        self._reject_browser_frame(sequence, ValueError("Invalid posture model prediction."))
                    continue
                elapsed = (contextual.last_inference_ms if contextual is not None
                           else (time.perf_counter() - started) * 1000)
                if self._stop.is_set():
                    break
                # A calibration/view command may arrive during native inference.
                # Discard that old observation before processing the queued control.
                with self._lock:
                    if generation != self._generation:
                        if sequence is not None:
                            self._complete_browser_frame(sequence)
                        continue
                if observer is not None:
                    if tracker is not None:
                        # Validate the capture generation immediately before commanding hardware.
                        with self._lock:
                            if self._stop.is_set() or generation != self._generation:
                                continue
                            now = time.monotonic()
                            fresh = now - captured <= tracker.config.lost_hold_s
                            center = prediction_center_x(prediction) if fresh and captured >= physical_settle_until else None
                            # Through _track_pan so a photo hand-in's hold (hold_pan) also stops this path.
                            last_output = self._track_pan(
                                tracker, servo, tracking_error(center), captured, now,
                                after_pulse=invalidate_pan_calibration if "pan_invalidates_calibration" in capabilities else None,
                            )
                            if last_output.action == "pulse" and servo is not None:
                                physical_settle_until = servo.busy_until + tracker.config.settle_s
                    if already_moving or (tracker is not None and last_output.camera_moving):
                        if "motion_suspension" in capabilities:
                            cast(MotionSuspendingPostureModel, posture_model).suspend()
                    else:
                        try:
                            prediction = validate_prediction(observer.predict_still(bgr, prediction, timestamp),
                                                             posture_model)
                        except (ValueError, TypeError) as error:
                            logger.warning("Dropping invalid still-frame prediction: %s", error)
                            if sequence is not None:
                                self._reject_browser_frame(sequence, ValueError("Invalid posture model prediction."))
                            continue

                height, width = rgb.shape[:2]
                if contextual is not None:
                    result = contextual.last_result
                else:
                    model_progress: CalibrationStatus = (cast(CalibratablePostureModel, posture_model).calibration_status()
                        if "calibration" in posture_model.capabilities
                        else {"status": "ready", "frames": 0, "required": 0})
                    result = (_moving_result(model_progress, prediction.person_count, person_detected=prediction.person_detected)
                              if already_moving else _model_result(prediction, model_progress))
                phone_in_hand_agreement = None
                if "local_details" in capabilities and result is not None and not (
                    already_moving or (tracker is not None and last_output.camera_moving)
                ):
                    details = cast(LocalPostureDetailsModel, posture_model).local_posture_details()
                    result["subject"] = details.subject
                    result["reason"] = details.subject["reason"] if details.subject["ambiguous"] else "model_prediction"
                    result["candidate"] = details.candidate
                    result["phoneDetected"] = details.phone_detected
                    if prediction.person_detected and prediction.person_count == 1 and not details.subject["ambiguous"]:
                        phone_in_hand_agreement = details.phone_in_hand_agreement
                if result is None:
                    raise RuntimeError("The posture model did not produce a result.")
                if not already_moving:
                    last_calibration = deepcopy(result["calibration"]) if _section(result, "calibration") else None
                extras: JsonObject | None = None
                moving = already_moving
                if tracker is not None:
                    if observer is None:
                        error_x = tracking_error(prediction_center_x(prediction))
                        last_output = self._track_pan(tracker, servo, error_x, captured)
                    if last_output.camera_moving and not already_moving:
                        result = _moving_result(last_calibration or {"status": previous_calibration_status, "frames": 0, "required": 0},
                                                prediction.person_count, person_detected=prediction.person_detected)
                    moving = already_moving or last_output.camera_moving
                    extras = {"lux_estimate": None if moving or lux is None else _bounded(lux, 100000),
                              "camera_moving": moving, "tracker_state": last_output.state}
                    self._update(trackerState=last_output.state, cameraMoving=moving)
                elif input_mode == "python_backend":
                    extras = {"lux_estimate": None if lux is None else _bounded(lux, 100000)}
                times.append(captured)
                while len(times) > 1 and captured - times[0] > 3:
                    times.popleft()
                fps = (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else 0.0
                if observer is not None:
                    elapsed = (time.perf_counter() - started) * 1000
                observation: JsonObject = {"type": "result", "result": result, "landmarks": [], "people": int(prediction.person_count),
                                       "fps": round(fps, 2), "inferenceMs": round(elapsed, 2), "width": width, "height": height}
                with self._lock:
                    if self._stop.is_set():
                        break
                    if generation != self._generation:
                        if sequence is not None:
                            self._complete_browser_frame(sequence)
                        continue
                    if self._keep_desk:
                        self._desk = None if moving else DeskFrame(
                            bgr, prediction, captured, _mean_luma(rgb), phone_in_hand_agreement,
                        )
                    frames = self._state["frames"]
                    self._state.update(observation=observation, fps=observation["fps"], inferenceMs=observation["inferenceMs"],
                                       frames=(frames if isinstance(frames, int) else 0) + 1, updatedAt=datetime.now(timezone.utc).isoformat())
                    preview = self._preview
                    if persistence is not None and result["calibration"]["status"] == "ready":
                        self._calibration = persistence.export_calibration()
                        active_calibration = deepcopy(self._calibration)
                if preview:
                    landmarks = (cast(Landmarks, cast(PreviewLandmarksModel, posture_model).preview_landmarks())
                                 if "preview_landmarks" in capabilities else [])
                    selected = _section(result, "subject").get("index")
                    preview_poses = [landmarks[selected]] if isinstance(selected, int) and 0 <= selected < len(landmarks) else landmarks
                    caption = result["posture"] + (" | Phone detected" if result.get("phoneDetected") else "")
                    preview_jpeg = _render_preview(rgb, preview_poses, caption, fps)
                    with self._lock:
                        if self._preview and not self._stop.is_set():
                            self._jpeg = preview_jpeg
                if captured - last_publish >= .2:
                    with self._lock:
                        if not self._stop.is_set() and generation == self._generation:
                            self._on_metadata(observation_metadata(observation, extras))
                            last_publish = captured
                progress = _section(result, "calibration")
                if persistence is not None and calibration_file and progress["status"] == "ready" and previous_calibration_status != "ready":
                    try:
                        save_calibration(persistence, calibration_file)
                        logger.info("Calibration saved view=%s path=%s; numeric neutral geometry only", self.snapshot()["view"], calibration_file)
                    except (OSError, ValueError, TypeError, KeyError) as error:
                        logger.warning("Calibration could not be saved path=%s detail=%s; the in-memory baseline remains active", calibration_file, error)
                previous_calibration_status = str(progress["status"])
                geometry = _section(result, "geometry")
                subject_info = _section(result, "subject")
                upper = _section(geometry, "upperBody")
                inclination = upper.get("neckInclinationDeg")
                transition = (result["posture"], result["candidate"], result["reason"], progress["status"], geometry.get("trackingMode"), subject_info.get("reason"))
                if (transition != previous_transition and captured - last_log >= .5) or captured - last_log >= 2:
                    logger.info("Pose posture=%s candidate=%s reason=%s confidence=%.3f calibration=%s:%s/%s mode=%s fps=%.1f inference_ms=%.1f input_mode=%s people=%s subject=%s selection=%s neck_source=%s neck_angle=%s",
                                result["posture"], result["candidate"], result["reason"], result["confidence"],
                                progress["status"], progress["frames"], progress["required"], geometry.get("trackingMode", "none"), fps, elapsed, input_mode,
                                subject_info.get("detected", 0), subject_info.get("index"), subject_info.get("reason", "unavailable"), upper.get("neckDepthSource"),
                                round(inclination, 1) if isinstance(inclination, (int, float)) else None)
                    previous_transition, last_log = transition, captured
                logger.debug("Pose geometry=%s", geometry)
                if sequence is not None:
                    self._complete_browser_frame(sequence)
        except Exception as error:
            failed = True
            self._update(status="error", error=str(error), message="Local camera processing failed. Check the terminal, then restart the camera.", observation=None, fps=0.0)
            logger.exception("Local camera processing failed")
        finally:
            self._update(trackerState=None, cameraMoving=False)
            if tracker is not None:
                # Stopping for any reason must leave the pan servo unpowered and the tracker idle.
                try:
                    if servo is not None:
                        servo.release()
                except Exception:
                    logger.exception("Could not release the pan servo")
                tracker.reset()
            if camera is not None:
                try:
                    camera.close()
                except Exception:
                    logger.exception("Could not release local vision resource")
            if posture_model is not None:
                try:
                    posture_model.close()
                except Exception:
                    logger.exception("Could not release local vision resource")
            elif inference is not None:
                try:
                    inference.close()
                except Exception:
                    logger.exception("Could not release local vision resource")
            with self._lock:
                self._jpeg = None
                self._desk = None
                self._browser_pending = None
                self._browser_active = None
                if not failed and self._state["status"] != "error":
                    self._state.update(status="stopped", message="Camera stopped. No simulated vision was selected.", observation=None, fps=0.0)
                self._frame_condition.notify_all()
            self._notify_unavailable()
            logger.info("Camera stopped index=%s failed=%s", index, failed)
