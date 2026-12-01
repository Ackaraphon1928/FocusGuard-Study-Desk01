"""Upper-body landmarks and held-phone evidence for the desk camera."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
import importlib
from pathlib import Path
import time

from typing import Any

import numpy as np
from numpy.typing import NDArray

POSTURE_CLASSES = ("GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT")
from . import desk_np as xp
from .desk_geometry import (
    FEATURE_DIM,
    CanonicalCalibration,
    extract_omni_canonical_features,
    fit_canonical_calibration,
    coco17_to_omni15,
)
from .desk_onnx import OmniGeoLifterONNX, OmniPrediction, make_ort_session
from .desk_phone import PhoneEvidenceConfig, phone_in_hand_agreement

cv2 = importlib.import_module("cv2")

PHONE_THRESHOLD = 0.09
ADAPTER_MODEL = "desk_posture_adapter.npz"
PHONE_MODEL = "yolox_nano_coco.onnx"
_COCO_PERSON = 0
_COCO_CELL_PHONE = 67


@dataclass(frozen=True)
class DeskPose:
    points: NDArray[Any]
    visibility: NDArray[Any]
    world: NDArray[Any] | None = None


class DeskLandmarker:
    """RTMPose-t on person boxes from the same YOLOX model used for phones."""

    _width, _height = 192, 256
    _mean = np.array((123.675, 116.28, 103.53), dtype=np.float32)
    _std = np.array((58.395, 57.12, 57.375), dtype=np.float32)

    def __init__(self, model: Path, detector: PhoneDetector) -> None:
        self._session = make_ort_session(model, num_threads=2)
        self._input = self._session.get_inputs()[0].name
        self._detector = detector
        self.select: Callable[[list[DeskPose]], DeskPose | None] | None = None

    def detect(self, frame: NDArray[Any], timestamp_ms: int | None = None) -> DeskPose | None:
        # Both ONNX detectors operate on independent frames.
        height, width = frame.shape[:2]
        boxes = self._detector.person_boxes(frame)
        candidates: list[DeskPose] = []
        if len(boxes):
            centers = (boxes[:, :2] + boxes[:, 2:]) * .5
            size = (boxes[:, 2:] - boxes[:, :2]) * 1.25
            scales = np.maximum(size[:, 0] / self._width, size[:, 1] / self._height)
            crops: list[NDArray[Any]] = []
            for center, scale in zip(centers, scales, strict=True):
                matrix = np.array(((1 / scale, 0, self._width / 2 - center[0] / scale),
                                   (0, 1 / scale, self._height / 2 - center[1] / scale)), dtype=np.float32)
                crop = cv2.warpAffine(frame, matrix, (self._width, self._height), flags=cv2.INTER_LINEAR)
                rgb = crop[..., ::-1].astype(np.float32)
                crops.append(((rgb - self._mean) / self._std).transpose(2, 0, 1))
            blob = np.ascontiguousarray(xp.stack(crops), dtype=np.float32)
            outputs = self._session.run(None, {self._input: blob})
            sx, sy = (np.asarray(output, dtype=np.float32)[:, :17] for output in outputs)
            xy = xp.stack((sx.argmax(axis=-1), sy.argmax(axis=-1)), axis=-1).astype(np.float32) / 2
            xy = (xy - (self._width / 2, self._height / 2)) * scales[:, None, None] + centers[:, None, :]
            visibility = np.minimum(sx.max(axis=-1), sy.max(axis=-1))
            for points, scores in zip(xy, visibility, strict=True):
                p2, vis = coco17_to_omni15(points, scores, width, height)
                candidates.append(DeskPose(p2, vis))
        return self.select(candidates) if self.select is not None else None

    def close(self) -> None:
        # ONNX Runtime releases the session with its owner.
        pass


class PhoneDetector:
    """COCO cell-phone detections from the official 416x416 YOLOX-Nano export."""

    def __init__(self, model: Path) -> None:
        self._session = make_ort_session(model, num_threads=2)
        self._input = self._session.get_inputs()[0].name
        self._size = 416
        grids: list[NDArray[Any]] = []
        strides: list[int] = []
        for stride in (8, 16, 32):
            y, x = np.indices((self._size // stride, self._size // stride))
            grids.append(xp.stack((x.ravel(), y.ravel()), axis=1))
            strides.extend([stride] * x.size)
        self._grid = xp.concatenate(grids).astype(np.float32)
        self._strides = np.asarray(strides, dtype=np.float32)[:, None]

    def candidate_boxes(
        self, frame: NDArray[Any], *, object_class: int = _COCO_CELL_PHONE, threshold: float = .025,
    ) -> tuple[NDArray[Any], NDArray[Any]]:
        height, width = frame.shape[:2]
        ratio = self._size / max(height, width)
        resized = cv2.resize(frame, (round(width * ratio), round(height * ratio)), interpolation=cv2.INTER_LINEAR)
        padded = np.full((self._size, self._size, 3), 114, dtype=np.uint8)
        padded[: resized.shape[0], : resized.shape[1]] = resized
        blob = np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32)
        output = np.asarray(self._session.run(None, {self._input: blob})[0], dtype=np.float32)[0]
        scores = output[:, 4] * output[:, 5 + object_class]
        candidates = scores >= threshold
        centers = (output[candidates, :2] + self._grid[candidates]) * self._strides[candidates]
        halves = np.exp(output[candidates, 2:4]) * self._strides[candidates] * 0.5
        boxes = xp.concatenate((centers - halves, centers + halves), axis=1) / ratio
        boxes /= np.array([width, height, width, height], dtype=np.float32)
        return boxes.clip(0.0, 1.0), scores[candidates]

    def person_boxes(self, frame: NDArray[Any]) -> NDArray[Any]:
        height, width = frame.shape[:2]
        boxes, scores = self.candidate_boxes(frame, object_class=_COCO_PERSON, threshold=.20)
        boxes = boxes * (width, height, width, height)
        sizes = boxes[:, 2:] - boxes[:, :2]
        valid = (sizes[:, 0] >= 16) & (sizes[:, 1] >= 16)
        boxes, sizes, scores = boxes[valid], sizes[valid], scores[valid]
        if not len(boxes):
            return boxes
        rects = xp.concatenate((boxes[:, :2], sizes), axis=1)
        selected = cv2.dnn.NMSBoxes(rects.tolist(), scores.tolist(), .20, .45)
        indices = np.asarray(selected, dtype=np.intp).reshape(-1)
        # Cap the per-frame pose cost. Consider the largest retained people first.
        areas = sizes[indices].prod(axis=1)
        return boxes[indices[areas.argsort()[::-1][:3]]]

    def scores(self, frame: NDArray[Any], pose: DeskPose) -> tuple[float, float]:
        boxes, scores = self.candidate_boxes(frame)
        if not len(boxes):
            return 0.0, 0.0
        points, visibility = pose.points, pose.visibility
        height, width = frame.shape[:2]
        aspect = width / height
        scale = max(float(xp.norm((points[7] - points[8]) * (aspect, 1))), 0.13)
        center = boxes.reshape(-1, 2, 2).mean(axis=1)
        shoulder = points[7:9][visibility[7:9] >= 0.4].mean(axis=0)
        delta = (center - shoulder) * (aspect, 1)
        near_upper_body = (
            (np.abs(delta[:, 0]) < 1.15 * scale)
            & (delta[:, 1] > -1.15 * scale) & (delta[:, 1] < 1.00 * scale)
        )
        wrists = points[11:13][visibility[11:13] >= 0.38]
        near_wrist = np.zeros(len(boxes), dtype=bool)
        if len(wrists):
            # A phone in someone's hand can partially overlap the detected wrist or
            # extend upward from it. Use distance to its box rather than its center.
            gap = np.maximum(np.maximum(boxes[:, None, :2] - wrists, wrists - boxes[:, None, 2:]), 0)
            near_wrist = xp.norm(gap * (aspect, 1), axis=2).min(axis=1) < 0.36 * scale
            scores = scores * xp.where(near_wrist, 1.0, 0.60)
        # Small detections entirely above the chest can be glasses or facial
        # features. A nearby wrist supports genuine phones raised to the face.
        above_torso = boxes[:, 3] < shoulder[1] - 0.06 * scale
        scores = scores * xp.where(above_torso & ~near_wrist, 0.35, 1.0)
        at_face_height = (visibility[0] >= 0.45) & (center[:, 1] <= points[0, 1] + 0.04 * scale)
        scores = scores * xp.where(at_face_height, 0.45, 1.0)
        extent = (boxes[:, 2:] - boxes[:, :2]) * (aspect, 1.0)
        elongation = extent.max(axis=1) / np.maximum(extent.min(axis=1), 1e-4)
        scores = scores * xp.clip(0.55 + 0.9 * (elongation - 1.0), 0.55, 1.0)
        return (
            float(np.max(scores[near_upper_body], initial=0.0)),
            float(np.max(scores[near_upper_body & near_wrist], initial=0.0)),
        )


def desk_features(
    points: NDArray[Any], visibility: NDArray[Any], world: NDArray[Any] | None,
    width: float, height: float, calibration: CanonicalCalibration | None = None, *, fixed_camera: bool = True,
) -> tuple[NDArray[Any], dict[str, NDArray[Any]]]:
    features, diagnostics = extract_omni_canonical_features(points, visibility, world, width, height, calibration)
    relative = np.zeros((*features.shape[:-1], 6), dtype=np.float32)
    front = features[..., 18] * features[..., 20] * (1.0 - features[..., 24])
    if fixed_camera and calibration is None:
        # Before calibration, the center of the view is a weak prior for
        # a face-forward desk camera. The calibrated model uses deltas instead.
        relative[..., 4] = front * xp.clip(diagnostics["nose_y_2d"], -0.35, 0.35)
        relative[..., 5] = front * xp.clip(diagnostics["m_sh_y_2d"], -0.35, 0.35)
    if fixed_camera and calibration is not None:
        neutral_scale = max(calibration.deyawed_body_scale, 0.08)
        zoom = np.log(np.maximum(diagnostics["deyawed_scale"], 0.02) / neutral_scale)
        # Screen height is meaningful only against a neutral reference from the
        # same fixed camera. Downweight it as the view or apparent size changes.
        stable_view = front * xp.clip((0.55 - np.abs(zoom)) / 0.25, 0.0, 1.0)
        relative[..., 0] = stable_view * xp.clip((diagnostics["nose_y_2d"] - calibration.nose_y_2d) / neutral_scale, -0.7, 0.7)
        relative[..., 1] = stable_view * xp.clip((diagnostics["m_sh_y_2d"] - calibration.m_sh_y_2d) / neutral_scale, -0.7, 0.7)
        relative[..., 2] = stable_view * xp.clip(zoom, -0.5, 0.5)
        relative[..., 3] = stable_view
    return xp.concatenate((features, relative), axis=-1), diagnostics


class DeskPostureAdapter:
    """Two hidden layers learned on camera examples with legacy replay."""

    def __init__(self, path: Path) -> None:
        with np.load(path, allow_pickle=False) as arrays:
            self.mean = arrays["mean"]
            self.std = arrays["std"]
            self.layers = [(arrays[f"weight{i}"], arrays[f"bias{i}"]) for i in range(3)]
            self.phone_threshold = float(arrays.get("phone_threshold", PHONE_THRESHOLD))

    def predict(self, features: NDArray[Any], prior: NDArray[Any]) -> NDArray[Any]:
        x = xp.clip((features - self.mean) / self.std, -8.0, 8.0)
        for weight, bias in self.layers[:-1]:
            x = np.tanh(x @ weight.T + bias)
        weight, bias = self.layers[-1]
        logits = np.log(np.maximum(prior, 1e-6)) + (x @ weight.T + bias)
        scores = np.exp(logits - logits.max(axis=-1, keepdims=True))
        return scores / scores.sum(axis=-1, keepdims=True)


@dataclass(frozen=True)
class DeskPrediction(OmniPrediction):
    posture: str = "NO_PERSON"
    phone_score: float = 0.0
    calibration_state: str = "zero-cal"
    phone_in_hand_agreement: float | None = None


class DeskCameraEngine:
    def __init__(
        self, models: Path, pose_model: Path, video: bool = False,
        phone_evidence: PhoneEvidenceConfig | None = None,
    ) -> None:
        self._phone_evidence = phone_evidence if phone_evidence is not None else PhoneEvidenceConfig()
        self._base = OmniGeoLifterONNX(models / "omni_geolifter.onnx", num_threads=1)
        self._adapter = DeskPostureAdapter(models / ADAPTER_MODEL)
        self._phone = PhoneDetector(models / PHONE_MODEL)
        self.landmarker = DeskLandmarker(pose_model, self._phone)
        self.calibration_frames = 18
        self.fixed_camera = True
        self._video = video
        self.clear_calibration()

    def clear_calibration(self) -> None:
        self.calibration: CanonicalCalibration | None = None
        self._samples: list[DeskPose] = []
        self._collecting = False
        self.reset_temporal()

    def reset_temporal(self) -> None:
        self._probs = None
        self._phone_at = 0.0
        self._phone_score = 0.0
        self._confirmed_phone_score = 0.0
        self._phone_streak = 0
        self._phone_in_hand_hits: deque[bool] = deque(maxlen=self._phone_evidence.window)

    def reset_calibration(self) -> None:
        self.clear_calibration()
        self._collecting = True

    @property
    def calibration_progress(self) -> tuple[str, int, int]:
        state = "collecting" if self._collecting else ("ready" if self.calibration else "needed")
        return state, len(self._samples) if state != "ready" else self.calibration_frames, self.calibration_frames

    def predict_pose(self, frame: NDArray[Any], pose: DeskPose | None) -> DeskPrediction:
        size = self.calibration_frames
        status = f"calibrating {len(self._samples)}/{size}" if self._collecting else ("ready" if self.calibration else "zero-cal")
        if pose is None:
            self._probs = None
            self._phone_at = self._phone_score = 0.0
            self._phone_streak = 0
            self._phone_in_hand_hits.clear()
            return DeskPrediction("NO_PERSON", 0.0, {}, {}, 1.0, False, False, "Show your face and shoulders", calibration_state=status)

        height, width = frame.shape[:2]
        if self._collecting and np.min(pose.visibility[[0, 7, 8]]) >= 0.55:
            self._samples.append(pose)
            if len(self._samples) >= size:
                worlds = [sample.world for sample in self._samples if sample.world is not None]
                world = xp.stack(worlds) if len(worlds) == len(self._samples) else None
                self.calibration = fit_canonical_calibration(
                    xp.stack([sample.points for sample in self._samples]),
                    xp.stack([sample.visibility for sample in self._samples]),
                    world, width, height,
                )
                self._samples.clear()
                self._collecting = False
                self._probs = None
            status = f"calibrating {len(self._samples)}/{size}" if self._collecting else "ready"

        features, diagnostics = desk_features(pose.points, pose.visibility, pose.world, width, height, self.calibration, fixed_camera=self.fixed_camera)
        prior, angles, uncertainty = self._base.predict(features[:FEATURE_DIM])
        probs = self._adapter.predict(features, prior)
        if self._video and self._probs is not None:
            probs = 0.45 * probs + 0.55 * self._probs
        self._probs = probs
        index = int(probs.argmax())
        posture = POSTURE_CLASSES[index]

        now = time.monotonic()
        phone = False
        phone_confidence = 0.0
        if not self._video:
            self._phone_score, _ = self._phone.scores(frame, pose)
            phone = self._phone_score >= self._adapter.phone_threshold
            phone_confidence = self._phone_score
        elif now >= self._phone_at:
            if now - self._phone_at > 1.0:  # drop samples after an interruption in capture
                self._phone_in_hand_hits.clear()
            self._phone_score, phone_in_hand_score = self._phone.scores(frame, pose)
            # The in-hand signal feeds the activity checks, so it needs a stricter score than the
            # UI-only phone flag: the adapter's tuned threshold is only a lower bound (unmeasured).
            floor = max(self._adapter.phone_threshold, self._phone_evidence.min_score)
            self._phone_in_hand_hits.append(phone_in_hand_score >= floor)
            self._phone_at = now + 0.50
            if self._phone_score >= self._adapter.phone_threshold:
                self._phone_streak = min(self._phone_streak + 1, 3)
                self._confirmed_phone_score = self._phone_score
            else:
                self._phone_streak = max(self._phone_streak - 1, 0)
        agreement = phone_in_hand_agreement(list(self._phone_in_hand_hits), self._phone_evidence)
        if self._video:
            phone = self._phone_streak >= 2 or agreement is not None
            phone_confidence = self._confirmed_phone_score
        label = "PHONE" if phone else posture
        return DeskPrediction(
            label=label, confidence=phone_confidence if phone else float(probs[index]),
            probs=dict(zip(POSTURE_CLASSES, map(float, probs), strict=True)),
            angles_deg=dict(zip(("cva_deg", "trunk_pitch_deg", "kyphosis_deg", "lat_tilt_deg"), map(float, angles), strict=True)),
            uncertainty=uncertainty, has_face=bool(diagnostics["has_face"]), is_side_view=bool(diagnostics["is_side_view"]),
            detail=f"Posture: {posture}  |  Phone: {'detected' if phone else 'clear'}  |  {status}",
            pts_2d=pose.points, vis_2d=pose.visibility, posture=posture,
            phone_score=self._phone_score, calibration_state=status,
            phone_in_hand_agreement=agreement,
        )

    def close(self) -> None:
        self.landmarker.close()
