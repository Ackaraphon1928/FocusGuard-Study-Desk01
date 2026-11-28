"""Picamera2 frame source. picamera2 is imported only when no camera is injected."""
from __future__ import annotations

import importlib
import logging
import math
import time
from collections.abc import Callable, Sequence
from typing import Any, Protocol, cast

import numpy as np

from backend.hardware.interfaces import Frame

log = logging.getLogger(__name__)

# One Picamera2 sensor mode ("size", "bit_depth", "crop_limits", ...). picamera2 ships no
# types and some drivers report malformed values, so the fields are checked where used.
SensorMode = dict[str, Any]


class _Request(Protocol):
    """The slice of picamera2.CompletedRequest used here."""

    def make_array(self, name: str) -> np.ndarray: ...

    def get_metadata(self) -> dict[str, Any]: ...

    def release(self) -> object: ...


class _Camera(Protocol):
    """The slice of picamera2.Picamera2 used here."""

    @property
    def sensor_modes(self) -> list[SensorMode]: ...

    def create_video_configuration(self, **kwargs: Any) -> object: ...

    def configure(self, config: object) -> object: ...

    def start(self) -> object: ...

    def stop(self) -> object: ...

    def close(self) -> object: ...

    def capture_request(self) -> _Request: ...


def _lux(value: object) -> float | None:
    try:
        lux = float(cast(float, value))
    except (TypeError, ValueError):
        return None
    return lux if math.isfinite(lux) and lux >= 0 else None


def _area(box: Sequence[Any]) -> int:
    return int(box[-2]) * int(box[-1])


def _valid_crop(mode: SensorMode) -> bool:
    try:
        crop = [float(v) for v in mode["crop_limits"]]
    except (TypeError, ValueError, KeyError):
        return False
    return len(crop) == 4 and all(v < 65535 for v in crop) and crop[2] > 0 and crop[3] > 0


def choose_full_fov_mode(sensor_modes: list[SensorMode], min_width: int) -> SensorMode | None:
    """Pick the smallest sensor mode that sees the whole sensor and is >= min_width wide.

    Full-FOV modes are those whose crop_limits area equals the largest crop area of any mode.
    If none is wide enough, the widest full-FOV mode is returned. If any mode has invalid
    crop data (some drivers report 65535 everywhere), the crop rule is ignored: the largest
    mode is the full sensor and the mode of exactly half its size (2x2 binned) is returned,
    else the largest mode. Empty or malformed data gives None.
    """
    try:
        modes = list(sensor_modes)
        if not modes:
            return None
        for m in modes:
            _ = (int(m["size"][0]), int(m["size"][1]), int(m["bit_depth"]))  # validate
        if not all(_valid_crop(m) for m in modes):
            largest = max(modes, key=lambda m: m["size"][0] * m["size"][1])
            lw, lh = largest["size"]
            for m in modes:
                if lw % 2 == 0 and lh % 2 == 0 and tuple(m["size"]) == (lw // 2, lh // 2):
                    return m
            return largest
        top = max(_area(m["crop_limits"]) for m in modes)
        full = [m for m in modes if _area(m["crop_limits"]) == top]
        wide = [m for m in full if m["size"][0] >= min_width]
        if wide:
            return min(wide, key=lambda m: m["size"][0] * m["size"][1])
        return max(full, key=lambda m: m["size"][0])
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def full_fov_size(mode: SensorMode, width: int) -> tuple[int, int]:
    """Output size of `width` columns keeping the aspect ratio (even height).

    The ratio comes from crop_limits, or from the mode's own size if the crop is invalid.
    """
    if _valid_crop(mode):
        cw, ch = mode["crop_limits"][2], mode["crop_limits"][3]
    else:
        cw, ch = mode["size"]
    return width, 2 * round(width * ch / cw / 2)


class PiCameraSource:
    def __init__(self, width: int = 640, height: int = 480, camera: _Camera | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 rotate: int = 0, full_fov: bool = True,
                 transform_factory: Callable[..., object] | None = None,
                 sensor_mode: tuple[int, int] | None = None):
        self._clock = clock
        if camera is None:
            picamera2 = importlib.import_module("picamera2")  # Pi-only (apt)

            camera = cast(_Camera, picamera2.Picamera2())
            try:
                extra: dict[str, Any] = {}
                main_size = (width, height)
                if full_fov:
                    try:
                        modes = camera.sensor_modes
                        mode = None
                        if sensor_mode is None:
                            mode = choose_full_fov_mode(modes, width)
                    except Exception:
                        log.debug("sensor_modes failed", exc_info=True)
                        mode, modes = None, None
                    if sensor_mode is not None and modes is not None:
                        want = tuple(sensor_mode)
                        mode = next((m for m in modes if tuple(m["size"]) == want), None)
                        if mode is None:
                            sizes = ", ".join(f"{m['size'][0]}x{m['size'][1]}" for m in modes)
                            raise ValueError(
                                f"CAMERA_SENSOR_MODE {want[0]}x{want[1]} not available; "
                                f"available sizes: {sizes}")
                    if mode is None:
                        log.warning("camera: full FOV unavailable, using default sensor mode")
                    else:
                        main_size = full_fov_size(mode, width)
                        extra["sensor"] = {"output_size": tuple(mode["size"]),
                                           "bit_depth": mode["bit_depth"]}
                        log.info("camera: full FOV via sensor mode %dx%d, output %dx%d",
                                 mode["size"][0], mode["size"][1], *main_size)
                if rotate == 180:
                    if transform_factory is None:
                        libcamera = importlib.import_module("libcamera")  # Pi-only
                        transform_factory = cast(Callable[..., object], libcamera.Transform)
                    extra["transform"] = transform_factory(hflip=1, vflip=1)
                # queue=False, buffer_count=2: capture_request() must return a fresh frame, not a
                # queued one exposed during a servo pulse (posture/tracking ignore frames while the
                # camera moves).
                camera.configure(
                    camera.create_video_configuration(
                        main={"size": main_size, "format": "RGB888"},
                        queue=False, buffer_count=2, **extra)
                )
                camera.start()
            except Exception:
                try:
                    camera.close()
                except Exception:
                    log.debug("camera close failed", exc_info=True)
                raise
        self._camera = camera
        self.last_error: str | None = None  # text of the latest failed read, for the disconnect message

    def _note_error(self, step: str, exc: Exception) -> None:
        self.last_error = f"{step} failed: {exc}" if str(exc) else f"{step} failed: {type(exc).__name__}"
        log.debug("camera %s", self.last_error, exc_info=True)

    def read(self) -> Frame | None:
        try:
            req = self._camera.capture_request()
        except Exception as exc:
            self._note_error("capture_request", exc)
            return None
        try:
            # "RGB888" is BGR in memory; flip to RGB and copy before release() recycles the buffer.
            image = np.ascontiguousarray(req.make_array("main")[..., ::-1])
            lux = _lux(req.get_metadata().get("Lux"))
            return Frame(image, self._clock(), lux)
        except Exception as exc:
            self._note_error("frame conversion", exc)
            return None
        finally:
            try:
                req.release()
            except Exception:
                log.debug("request release failed", exc_info=True)

    def close(self) -> None:
        for step in ("stop", "close"):
            try:
                getattr(self._camera, step)()
            except Exception:
                log.debug("camera %s failed", step, exc_info=True)
