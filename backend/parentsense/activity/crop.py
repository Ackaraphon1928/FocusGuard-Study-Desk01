"""The desk-region crop for a tier-3 check (spec v3 sections 5.4 and 8.3).

A crop is a JPEG held in RAM for one check. This module never writes, logs or names one: the caller
keeps the bytes in a local variable and drops them after the reply. It never returns a full frame.

Region: from just below the shoulder line to the bottom of the frame, with both hands and a margin
(from keypoints when the posture model has them); else the lower part of ``person_box``; else the
fixed lower half of the home view. ``cv2`` is the optional vision extra and is imported on use.
"""

from __future__ import annotations

import importlib
import math
from typing import Any, Protocol, cast

import numpy as np

from ...vision.contract import BGRImage, PosturePrediction
from .constants import (
    CROP_BOX_LOWER_FRACTION,
    CROP_FALLBACK_TOP,
    CROP_JPEG_QUALITY,
    CROP_LONG_SIDE,
    CROP_MARGIN,
    CROP_MIN_SIDE,
    CROP_SHOULDER_MARGIN,
    CROP_RETRY_QUALITY,
    CROP_TARGET_BYTES,
)

__all__ = ["Cv2Codec", "CropCodec", "crop_region", "desk_crop"]

Region = tuple[int, int, int, int]  # x0, y0, x1, y1 in pixels; x1 and y1 are exclusive


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def _fractions(prediction: PosturePrediction) -> tuple[float, float, float, float]:
    """The region as (left, top, right, bottom) fractions of the frame."""
    points = prediction.keypoints or {}
    shoulders = [points[name] for name in ("left_shoulder", "right_shoulder") if name in points]
    if shoulders:
        top = _clamp(max(y for _, y in shoulders) + CROP_SHOULDER_MARGIN)  # a little below the lower shoulder
        across = [x for x, _ in shoulders] + [points[name][0] for name in ("left_wrist", "right_wrist") if name in points]
        return _clamp(min(across) - CROP_MARGIN), _clamp(top), _clamp(max(across) + CROP_MARGIN), 1.0
    box = prediction.person_box
    if box is not None:
        x0, y0, x1, y1 = box
        top = y1 - CROP_BOX_LOWER_FRACTION * (y1 - y0)
        return _clamp(x0 - CROP_MARGIN), _clamp(top), _clamp(x1 + CROP_MARGIN), 1.0
    return 0.0, CROP_FALLBACK_TOP, 1.0, 1.0


def crop_region(shape: tuple[int, ...], prediction: PosturePrediction | None) -> Region | None:
    """Pixel region of the desk crop for a frame of ``shape`` (height, width, ...), or ``None``
    when no person is seen. A region too small to be useful falls back to the fixed lower half."""
    if prediction is None or not prediction.person_detected:
        return None
    height, width = shape[0], shape[1]
    left, top, right, bottom = _fractions(prediction)
    region = (
        math.floor(left * width), math.ceil(top * height), math.ceil(right * width), math.ceil(bottom * height),
    )
    if region[2] - region[0] < CROP_MIN_SIDE or region[3] - region[1] < CROP_MIN_SIDE:
        region = (0, math.ceil(CROP_FALLBACK_TOP * height), width, height)
    return region


class CropCodec(Protocol):
    """Resize and JPEG-encode a BGR crop. The default uses OpenCV; tests inject a Pillow-backed fake."""

    def resize(self, image: BGRImage, size: tuple[int, int]) -> BGRImage: ...

    def encode(self, image: BGRImage, quality: int) -> bytes: ...


class Cv2Codec:
    """The real codec. ``cv2`` is the optional vision extra, imported when the first crop is made."""

    def __init__(self) -> None:
        # Not installed in every environment, so Any is unavoidable.
        self._cv2: Any = importlib.import_module("cv2")

    def resize(self, image: BGRImage, size: tuple[int, int]) -> BGRImage:
        return cast(BGRImage, self._cv2.resize(image, size, interpolation=self._cv2.INTER_AREA))

    def encode(self, image: BGRImage, quality: int) -> bytes:
        ok, encoded = self._cv2.imencode(".jpg", image, [self._cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise ValueError("The desk crop could not be encoded.")
        return cast(bytes, encoded.tobytes())


def desk_crop(frame: BGRImage, prediction: PosturePrediction | None, codec: CropCodec | None = None) -> bytes | None:
    """The desk crop as JPEG bytes (long side at most 640 px, about 40 KB), or ``None`` without a person."""
    region = crop_region(frame.shape, prediction)
    if region is None:
        return None
    x0, y0, x1, y1 = region
    codec = codec or Cv2Codec()
    image = np.ascontiguousarray(frame[y0:y1, x0:x1])
    long_side = max(image.shape[0], image.shape[1])
    if long_side > CROP_LONG_SIDE:
        scale = CROP_LONG_SIDE / long_side
        image = codec.resize(image, (max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale))))
    jpeg = codec.encode(image, CROP_JPEG_QUALITY)
    if len(jpeg) > CROP_TARGET_BYTES:
        jpeg = codec.encode(image, CROP_RETRY_QUALITY)  # once; the Lambda accepts what arrives
    return jpeg
