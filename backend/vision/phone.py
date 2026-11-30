"""Local cell-phone evidence from the optional pinned EfficientDet-Lite2 model."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import math
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

import numpy as np
from numpy.typing import NDArray

from ..config import configured_path, load_backend_env
from ..models import MIN_PHONE_SCORE


PHONE_MODEL_SHA256 = "b3f50554cb0ea559e90328845f7d9ba4d13c8bff372914d24e06bc8bb72fa896"
PHONE_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/object_detector/"
                   "efficientdet_lite2/int8/latest/efficientdet_lite2.tflite")
DEFAULT_PHONE_MODEL = Path(__file__).resolve().parent / "models" / "efficientdet_lite2_int8.tflite"
WIDE_ASPECT_RATIO = 2.25
MAX_WIDE_WINDOWS = 8


def _verify_phone_model(path: Path) -> Path:
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != PHONE_MODEL_SHA256:
        raise ValueError(f"Phone model SHA256 mismatch: {path}; expected {PHONE_MODEL_SHA256}.")
    return path


def ensure_phone_model(path: str | Path | None = None, *, download: bool = False) -> Path:
    """Verify an existing object model or download it during explicit setup."""
    configured = Path(path).expanduser() if path is not None else configured_path("PHONE_MODEL")
    target = (configured or DEFAULT_PHONE_MODEL).resolve()
    if target.is_file() or not download:
        return _verify_phone_model(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix="phone-") as directory:
        temporary = Path(directory) / target.name
        with urlopen(PHONE_MODEL_URL, timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output)
        _verify_phone_model(temporary).replace(target)
    return target


class PhoneDetector:
    """Recognize a visible cell phone using RGB frames directly on the device."""

    def __init__(self, model_path: Path) -> None:
        # MediaPipe is an optional dependency of the vision worker.
        self.mp = importlib.import_module("mediapipe")
        python = importlib.import_module("mediapipe.tasks.python")
        vision = importlib.import_module("mediapipe.tasks.python.vision")
        options = vision.ObjectDetectorOptions(
            base_options=python.BaseOptions(model_asset_path=str(model_path),
                                            delegate=python.BaseOptions.Delegate.CPU),
            running_mode=vision.RunningMode.IMAGE,
            max_results=5,
            score_threshold=MIN_PHONE_SCORE,
            category_allowlist=["cell phone"],
        )
        self.detector = vision.ObjectDetector.create_from_options(options)

    def _detect_tile(self, rgb: NDArray[np.uint8], height: int, pad: int) -> float | None:
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        scores: list[float] = []
        for hit in self.detector.detect(image).detections:
            box = hit.bounding_box
            if pad:
                # Crop windows add neutral rows above and below. Require the box
                # to occupy real pixels and reject a near-full-width tile box.
                visible_height = min(pad + height, box.origin_y + box.height) - max(pad, box.origin_y)
                if (not .06 * rgb.shape[1] <= box.width <= .8 * rgb.shape[1]
                        or visible_height < max(.12 * height, .55 * box.height)):
                    continue
            scores.extend(float(category.score) for category in hit.categories
                          if category.category_name == "cell phone" and category.score >= MIN_PHONE_SCORE)
        return max(scores, default=None)

    def detect(self, rgb: NDArray[np.uint8]) -> float | None:
        height, width = rgb.shape[:2]
        if min(height, width) < 32:
            return None
        if width / height <= WIDE_ASPECT_RATIO:
            return self._detect_tile(rgb, height, pad=0)

        # A wide, shallow capture shrinks the phone when MediaPipe resizes the
        # entire image. Overlapping windows keep the object at a useful scale.
        # Two padding depths support partially clipped phones and closer views.
        tile_width = round(height * 1.75)
        last = width - tile_width
        intervals = min(MAX_WIDE_WINDOWS - 1, math.ceil(last / height))
        offsets = [round(step * last / intervals) for step in range(intervals + 1)]
        offsets.sort(key=lambda position: abs(position - last / 2))
        for pad in (round(height / 4), round(height / 2)):
            padded = np.zeros((height + 2 * pad, width, 3), dtype=np.uint8)
            padded[pad:pad + height] = rgb
            for x in offsets:
                score = self._detect_tile(padded[:, x:x + tile_width], height, pad)
                if score is not None:
                    return score
        return None

    def close(self) -> None:
        self.detector.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download the optional model when missing.")
    parser.add_argument("--model", type=Path, help="Model path; overrides PHONE_MODEL.")
    args = parser.parse_args()
    load_backend_env()
    model = ensure_phone_model(args.model, download=args.download)
    print(f"Verified local phone model: {model}\nSHA256 {PHONE_MODEL_SHA256}")


if __name__ == "__main__":
    main()
