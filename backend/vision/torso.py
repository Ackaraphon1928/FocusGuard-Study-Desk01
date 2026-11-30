"""Local silhouette evidence for a front camera with a cropped upper body."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import math
from pathlib import Path
import shutil
import tempfile
from typing import TypeAlias, cast
from urllib.request import urlopen

import numpy as np
from numpy.typing import NDArray

from ..config import configured_path, load_backend_env
from .records import TorsoSignals


TORSO_MODEL_SHA256 = "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0"
TORSO_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/image_segmenter/"
                   "selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite")
DEFAULT_TORSO_MODEL = Path(__file__).resolve().parent / "models" / "selfie_multiclass_256x256.tflite"
MIN_FRAME_EDGE = 32
MIN_GARMENT_AREA = .06
MIN_GARMENT_SPAN = .18
MAX_ANCHOR_DISTANCE = .25
_Components: TypeAlias = tuple[int, NDArray[np.int32], NDArray[np.int32], NDArray[np.float64]]


def _verify_torso_model(path: Path) -> Path:
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != TORSO_MODEL_SHA256:
        raise ValueError(f"Torso model SHA256 mismatch: {path}; expected {TORSO_MODEL_SHA256}.")
    return path


def ensure_torso_model(path: str | Path | None = None, *, download: bool = False) -> Path:
    """Verify the pinned MediaPipe model or download it during explicit setup."""
    configured = Path(path).expanduser() if path is not None else configured_path("TORSO_MODEL")
    target = (configured or DEFAULT_TORSO_MODEL).resolve()
    if target.is_file() or not download:
        return _verify_torso_model(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="torso-") as directory:
        temporary = Path(directory) / target.name
        with urlopen(TORSO_MODEL_URL, timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        _verify_torso_model(temporary).replace(target)
    return target


def extract_torso_signals(confidence: NDArray[np.float32], anchor: float | None = None) -> TorsoSignals | None:
    """Measure the garment component and prominent visible skin/hair above it.

    The pinned model's confidence masks are ordered background, hair, body skin,
    face skin, clothes, and accessories. Use the largest unambiguous garment
    during calibration and the neutral garment center to associate later frames.
    """
    if confidence.ndim != 3 or confidence.shape[0] != 6:
        return None
    height, width = confidence.shape[1:]
    if min(height, width) < MIN_FRAME_EDGE:
        return None
    cv2 = importlib.import_module("cv2")
    frame_area = height * width
    garment = (confidence[4] > .30).astype(np.uint8)
    garment[int(height * .88):] = 0
    kernel = np.ones((max(3, height // 9), max(3, width // 22)), dtype=np.uint8)
    joined = cv2.morphologyEx(garment, cv2.MORPH_CLOSE, kernel)
    count, labels, stats, centers = cast(_Components, cv2.connectedComponentsWithStats(joined))
    candidates = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= frame_area * MIN_GARMENT_AREA
                  and stats[i, cv2.CC_STAT_WIDTH] >= width * MIN_GARMENT_SPAN
                  and stats[i, cv2.CC_STAT_HEIGHT] >= height * .25]
    if anchor is not None and math.isfinite(anchor) and 0 <= anchor <= 1:
        distance = {i: abs(float(centers[i, 0]) / width - anchor) for i in candidates}
        candidates = [i for i in candidates if distance[i] <= MAX_ANCHOR_DISTANCE]
        candidates.sort(key=distance.__getitem__)
        if len(candidates) > 1 and distance[candidates[1]] - distance[candidates[0]] < .08:
            return None
    else:
        candidates.sort(key=lambda i: stats[i, cv2.CC_STAT_AREA], reverse=True)
        if len(candidates) > 1 and stats[candidates[0], cv2.CC_STAT_AREA] < 1.5 * stats[candidates[1], cv2.CC_STAT_AREA]:
            return None
    if not candidates:
        return None

    i = candidates[0]
    selected = labels == i
    x = np.nonzero(selected)[1]
    left, right = (float(v) for v in np.quantile(x, [.04, .96]))  # pyright: ignore[reportUnknownMemberType]
    span = right - left
    if span < width * MIN_GARMENT_SPAN:
        return None
    start, stop = max(0, int(left - span * .1)), min(width, int(right + span * .1))
    head = ((confidence[2] + confidence[3]) > .40) | (confidence[1] > .40)
    head[int(height * .72):] = False
    head[:, :start] = False
    head[:, stop:] = False
    head_count, head_labels, head_stats, _ = cast(_Components, cv2.connectedComponentsWithStats(head.astype(np.uint8)))
    head_index = max(range(1, head_count), key=lambda j: head_stats[j, cv2.CC_STAT_AREA], default=0)
    head_area = int(head_stats[head_index, cv2.CC_STAT_AREA]) if head_index else 0
    skin_x = skin_level = None
    if head_area >= max(8, .001 * frame_area):
        y, x = np.nonzero(head_labels == head_index)
        skin_x = float(np.median(x)) / width
        skin_level = float(np.quantile(y, .95)) / height  # pyright: ignore[reportUnknownMemberType]
    hair_area = (confidence[1, :, int(left):int(right)] > .45).sum()
    observed_clothes: NDArray[np.float32] = confidence[4][selected & (garment > 0)]
    if not len(observed_clothes):
        return None
    return {"centerX": (left + right) / (2 * width), "span": span / width,
            "area": int(stats[i, cv2.CC_STAT_AREA]) / frame_area, "skinX": skin_x, "skinLevel": skin_level,
            "skinArea": head_area / frame_area, "hairArea": hair_area / frame_area, "personSpan": None,
            "confidence": min(.90, .55 + .35 * float(observed_clothes.mean()))}


class TorsoDetector:
    """Compute derived geometry in memory from each RGB frame supplied by Python."""

    def __init__(self, model_path: Path, person_model_path: Path | None = None) -> None:
        self.mp = importlib.import_module("mediapipe")
        python = importlib.import_module("mediapipe.tasks.python")
        vision = importlib.import_module("mediapipe.tasks.python.vision")
        self.segmenter = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=python.BaseOptions(model_asset_path=str(model_path), delegate=python.BaseOptions.Delegate.CPU),
            running_mode=vision.RunningMode.IMAGE, output_confidence_masks=True, output_category_mask=False))
        self.person_detector = None
        if person_model_path is not None:
            try:
                self.person_detector = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                    base_options=python.BaseOptions(model_asset_path=str(person_model_path), delegate=python.BaseOptions.Delegate.CPU),
                    running_mode=vision.RunningMode.IMAGE, max_results=10, score_threshold=.08,
                    category_allowlist=["person"]))
            except BaseException:
                self.segmenter.close()
                raise

    def detect(self, rgb: NDArray[np.uint8], anchor: float | None = None) -> TorsoSignals | None:
        height, width = rgb.shape[:2]
        if min(height, width) < MIN_FRAME_EDGE:
            return None
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self.segmenter.segment(image)
        if not result.confidence_masks:
            return None
        masks: NDArray[np.float32] = np.stack([point.numpy_view().squeeze() for point in result.confidence_masks])  # pyright: ignore[reportUnknownMemberType]
        signals = extract_torso_signals(masks, anchor)
        if signals is not None and self.person_detector is not None:
            candidates: list[tuple[float, float]] = []
            for detection in self.person_detector.detect(image).detections:
                box = detection.bounding_box
                left = max(0, int(box.origin_x)) / width
                right = min(width, int(box.origin_x + box.width)) / width
                span = right - left
                center = (left + right) / 2
                if (span >= max(.18, signals["span"] * .4) and left <= signals["centerX"] <= right
                        and box.height >= height * .40 and detection.categories):
                    score = float(detection.categories[0].score) - abs(center - signals["centerX"])
                    candidates.append((score, span))
            if candidates:
                signals["personSpan"] = max(candidates)[1]
        return signals

    def close(self) -> None:
        try:
            self.segmenter.close()
        finally:
            if self.person_detector is not None:
                self.person_detector.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download the optional model when missing.")
    parser.add_argument("--model", type=Path, help="Model path; overrides TORSO_MODEL.")
    args = parser.parse_args()
    load_backend_env()
    model = ensure_torso_model(args.model, download=args.download)
    print(f"Verified local torso model: {model}\nSHA256 {TORSO_MODEL_SHA256}")


if __name__ == "__main__":
    main()
