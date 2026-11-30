"""Read a homework page from an in-memory camera frame."""

from __future__ import annotations

import importlib
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import numpy as np

from ...vision.contract import BGRImage
from ..activity.crop import CropCodec, Cv2Codec
from .capture import CaptureUnavailable

_LONG_SIDE = 2000
_MAX_BYTES = 10 * 1024 * 1024
Point = tuple[int, int]
Corners = tuple[Point, Point, Point, Point]


@dataclass(frozen=True)
class PageCrop:
    image: BGRImage = field(repr=False)
    corners: Corners


class PageRejected(ValueError):
    """The captured image cannot be used for hand-in."""


def _opencv() -> Any:
    try:
        return importlib.import_module("cv2")
    except ImportError as exc:
        raise CaptureUnavailable("Photo capture is unavailable on this desk") from exc


def _corners(polygon: Any) -> Corners:
    points: list[Point] = [(int(x), int(y)) for x, y in polygon.reshape(4, 2)]
    start = min(range(4), key=lambda index: sum(points[index]))
    a, b, c, d = points[start:] + points[:start]
    cross = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])
    return (a, b, c, d) if cross > 0 else (a, d, c, b)


def _bounded_size(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, _LONG_SIDE / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def find_page(frame: BGRImage) -> PageCrop | None:
    height, width = frame.shape[:2]
    if height < 2 or width < 2:
        return None
    cv = _opencv()
    gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
    edges = cv.Canny(cv.GaussianBlur(gray, (5, 5), 0), 50, 150)
    contours, _ = cv.findContours(edges, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
    area = height * width * 0.2
    best: Corners | None = None
    for contour in contours:
        perimeter = cv.arcLength(contour, True)
        polygon = cv.approxPolyDP(contour, 0.02 * perimeter, True)
        if len(polygon) != 4 or not cv.isContourConvex(polygon):
            continue
        candidate = cv.contourArea(polygon)
        if candidate >= area:
            best, area = _corners(polygon), candidate
    if best is None:
        return None
    a, b, c, d = best
    page_width = round(max(math.dist(a, b), math.dist(c, d)))
    page_height = round(max(math.dist(a, d), math.dist(b, c)))
    out_width, out_height = _bounded_size(page_width, page_height)
    target = np.array(
        [(0, 0), (out_width - 1, 0), (out_width - 1, out_height - 1), (0, out_height - 1)],
        dtype=np.float32,
    )
    transform = cv.getPerspectiveTransform(np.array(best, dtype=np.float32), target)
    crop = cast(BGRImage, cv.warpPerspective(frame, transform, (out_width, out_height)))
    return PageCrop(crop, best)


@lru_cache(maxsize=1)
def _face_cascade() -> Any:
    cv = _opencv()
    detector = cv.CascadeClassifier(str(Path(cv.data.haarcascades) / "haarcascade_frontalface_default.xml"))
    if detector.empty():
        raise CaptureUnavailable("Face detection is unavailable on this desk")
    return detector


def has_face(image: BGRImage) -> bool:
    cv = _opencv()
    gray = cv.cvtColor(image, cv.COLOR_BGR2GRAY)
    return len(_face_cascade().detectMultiScale(gray, minSize=(60, 60))) > 0


def page_jpeg(image: BGRImage, codec: CropCodec | None = None) -> bytes:
    if codec is None:
        _opencv()
        codec = Cv2Codec()
    height, width = image.shape[:2]
    dimensions = _bounded_size(width, height)
    if dimensions != (width, height):
        image = codec.resize(image, dimensions)
    jpeg = codec.encode(image, 85)
    if not jpeg or len(jpeg) > _MAX_BYTES:
        raise PageRejected("Couldn't prepare the photo. Try again.")
    return jpeg
