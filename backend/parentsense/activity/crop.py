"""The image for a tier-3 check (spec v3 sections 5.4 and 8.3).

Owner decision (2026-12-02): the check image is the WHOLE camera frame, head and face included,
downscaled so its long side is at most 640 px. The camera faces the student, because posture and pan
tracking need the face, so a below-the-shoulders crop showed mostly torso and the cloud model answered
UNCLEAR almost every time. The owner accepted the privacy trade-off and lists it as a limitation (a
higher or vertical camera mount might allow desk-only crops later). The names ``desk_crop`` and
``crop_region`` are kept so callers do not change.

The image is a JPEG held in RAM for one check. This module never writes, logs or names one: the caller
keeps the bytes in a local variable and drops them after the reply. No person in view gives no image.
``cv2`` is the optional vision extra and is imported on use.
"""

from __future__ import annotations

import importlib
from typing import Any, Protocol, cast

import numpy as np

from ...vision.contract import BGRImage, PosturePrediction
from .constants import CROP_JPEG_QUALITY, CROP_LONG_SIDE, CROP_RETRY_QUALITY, CROP_TARGET_BYTES

__all__ = ["Cv2Codec", "CropCodec", "crop_region", "desk_crop"]

Region = tuple[int, int, int, int]  # x0, y0, x1, y1 in pixels; x1 and y1 are exclusive


def crop_region(shape: tuple[int, ...], prediction: PosturePrediction | None) -> Region | None:
    """Pixel region of the check image for a frame of ``shape`` (height, width, ...): the whole
    frame when a person is seen, ``None`` when not."""
    if prediction is None or not prediction.person_detected:
        return None
    return 0, 0, shape[1], shape[0]


class CropCodec(Protocol):
    """Resize and JPEG-encode a BGR image. The default uses OpenCV; tests inject a Pillow-backed fake."""

    def resize(self, image: BGRImage, size: tuple[int, int]) -> BGRImage: ...

    def encode(self, image: BGRImage, quality: int) -> bytes: ...


class Cv2Codec:
    """The real codec. ``cv2`` is the optional vision extra, imported when the first image is made."""

    def __init__(self) -> None:
        # Not installed in every environment, so Any is unavoidable.
        self._cv2: Any = importlib.import_module("cv2")

    def resize(self, image: BGRImage, size: tuple[int, int]) -> BGRImage:
        return cast(BGRImage, self._cv2.resize(image, size, interpolation=self._cv2.INTER_AREA))

    def encode(self, image: BGRImage, quality: int) -> bytes:
        ok, encoded = self._cv2.imencode(".jpg", image, [self._cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            raise ValueError("The check image could not be encoded.")
        return cast(bytes, encoded.tobytes())


def desk_crop(frame: BGRImage, prediction: PosturePrediction | None, codec: CropCodec | None = None) -> bytes | None:
    """The whole frame as JPEG bytes (long side at most 640 px, tens of KB), or ``None`` without a person."""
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
