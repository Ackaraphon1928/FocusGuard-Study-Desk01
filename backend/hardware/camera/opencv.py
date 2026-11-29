"""OpenCV (USB/laptop) frame source. cv2 is imported only when no capture is injected."""
from __future__ import annotations

import importlib
import logging
import time
from collections.abc import Callable
from typing import Protocol, cast

import numpy as np

from backend.hardware.interfaces import Frame

log = logging.getLogger(__name__)

_CAP_PROP_FRAME_WIDTH = 3  # cv2.CAP_PROP_FRAME_WIDTH
_CAP_PROP_FRAME_HEIGHT = 4  # cv2.CAP_PROP_FRAME_HEIGHT


class _Capture(Protocol):
    """The slice of cv2.VideoCapture used here."""

    def set(self, prop_id: int, value: float) -> object: ...

    def read(self) -> tuple[bool, np.ndarray | None]: ...

    def release(self) -> object: ...


class OpenCVCameraSource:
    def __init__(self, index: int = 0, width: int = 640, height: int = 480,
                 capture: _Capture | None = None,
                 clock: Callable[[], float] = time.monotonic, rotate: int = 0):
        self._clock = clock
        self._rotate = rotate
        if capture is None:
            cv2 = importlib.import_module("cv2")
            capture = cast(_Capture, cv2.VideoCapture(index))
        capture.set(_CAP_PROP_FRAME_WIDTH, width)
        capture.set(_CAP_PROP_FRAME_HEIGHT, height)
        self._capture = capture
        self.last_error: str | None = None  # text of the latest failed read, for the disconnect message

    def read(self) -> Frame | None:
        try:
            ok, bgr = self._capture.read()
        except Exception as exc:
            self.last_error = f"read failed: {exc}" if str(exc) else f"read failed: {type(exc).__name__}"
            log.debug("opencv %s", self.last_error, exc_info=True)
            return None
        if not ok or bgr is None:
            self.last_error = "read returned no frame"
            log.debug("opencv read returned no frame")
            return None
        rgb = bgr[..., ::-1]
        if self._rotate == 180:
            rgb = rgb[::-1, ::-1]
        return Frame(np.ascontiguousarray(rgb), self._clock(), None)

    def close(self) -> None:
        try:
            self._capture.release()
        except Exception:
            log.debug("capture release failed", exc_info=True)
