"""Build the Hardware bundle for the `pi` or `laptop` profile."""
from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, TypeVar

from backend.hardware.actuators.buzzer import PWMBuzzer
from backend.hardware.actuators.servo import HardwarePWMServo
from backend.hardware.camera.opencv import OpenCVCameraSource
from backend.hardware.camera.picamera import PiCameraSource
from backend.hardware.fakes import LoggingBuzzer, LoggingServo, ScriptedFrameSource, UnavailableSensor
from backend.hardware.sensors.dht11 import DHT11Sensor
from backend.hardware.interfaces import Buzzer, FrameSource, PanServo, Sensor
from backend.hardware.sensors.mic import I2SMicSensor

log = logging.getLogger(__name__)

PROFILES = ("pi", "laptop")
PARTS = frozenset({"camera", "servo", "buzzer", "dht11", "mic"})


class Closeable(Protocol):
    def close(self) -> None: ...


_T = TypeVar("_T")
_P = TypeVar("_P", bound=Closeable)


@dataclass
class Hardware:
    profile: str
    frames: FrameSource
    servo: PanServo
    buzzer: Buzzer
    sensors: dict[str, Sensor] = field(default_factory=dict[str, Sensor])
    errors: dict[str, str] = field(default_factory=dict[str, str])

    def close(self) -> None:
        steps = [("frames", self.frames), ("servo", self.servo), ("buzzer", self.buzzer)]
        steps += [(f"sensor {n}", s) for n, s in self.sensors.items()]
        for name, part in steps:
            try:
                part.close()
            except Exception as exc:  # best-effort
                log.warning("closing %s failed: %s", name, exc)


def detect_profile(env: Mapping[str, str], model_file: Path = Path("/proc/device-tree/model")) -> str:
    value = env.get("HARDWARE_PROFILE")
    if value:
        return value
    try:
        text = Path(model_file).read_text(errors="replace")
    except OSError:
        return "laptop"
    return "pi" if "Raspberry Pi" in text else "laptop"


def _num(env: Mapping[str, str], name: str, default: str, cast: Callable[[str], _T]) -> _T:
    raw = env.get(name, default)
    try:
        return cast(raw)
    except (TypeError, ValueError):
        raise ValueError(f"invalid value for {name}: {raw!r}") from None


@dataclass(frozen=True)
class CameraSettings:
    index: int
    width: int
    height: int
    rotate: int
    full_fov: bool
    sensor_mode: tuple[int, int] | None


def camera_settings(env: Mapping[str, str]) -> CameraSettings:
    """Parse and validate the CAMERA_* variables shared by every camera source."""
    index = _num(env, "CAMERA_INDEX", "0", int)
    width = _num(env, "CAMERA_WIDTH", "640", int)
    height = _num(env, "CAMERA_HEIGHT", "480", int)
    rotate = _num(env, "CAMERA_ROTATE", "0", int)
    if rotate not in (0, 180):
        raise ValueError("CAMERA_ROTATE must be 0 or 180")
    full_fov = _num(env, "CAMERA_FULL_FOV", "1", int)
    if full_fov not in (0, 1):
        raise ValueError("CAMERA_FULL_FOV must be 0 or 1")
    sensor_mode: tuple[int, int] | None = None
    raw_mode = env.get("CAMERA_SENSOR_MODE", "").strip()
    if raw_mode:
        try:
            w, h = (int(v) for v in raw_mode.lower().split("x"))
            if w <= 0 or h <= 0:
                raise ValueError
        except ValueError:
            raise ValueError(f"invalid value for CAMERA_SENSOR_MODE: {raw_mode!r} (use WxH)") from None
        sensor_mode = (w, h)
    return CameraSettings(index, width, height, rotate, bool(full_fov), sensor_mode)


def _open_buzzer() -> PWMBuzzer:
    """Open the GPIO output now so an init failure lands in Hardware.errors, not in the first beep."""
    buzzer = PWMBuzzer()
    buzzer.open()
    return buzzer


def build_hardware(
    profile: str | None = None,
    env: Mapping[str, str] = os.environ,
    *,
    skip: frozenset[str] | set[str] = frozenset(),
    tolerant: bool = False,
) -> Hardware:
    unknown = set(skip) - PARTS
    if unknown:
        raise ValueError(f"unknown skip names: {sorted(unknown)}")
    profile = profile or detect_profile(env)
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; expected one of {PROFILES}")

    camera = camera_settings(env)
    trim = _num(env, "SERVO_NEUTRAL_TRIM", "0.0", float)
    pi = profile == "pi"

    built: list[Closeable] = []  # in build order, for cleanup on failure
    errors: dict[str, str] = {}

    def make(part: str, factory: Callable[[], _P], fallback: Callable[[], _P]) -> _P:
        if part in skip:
            obj = fallback()
        elif tolerant:
            try:
                obj = factory()
            except Exception as exc:
                log.warning("%s unavailable, using fallback: %s", part, exc)
                errors[part] = str(exc)
                obj = fallback()
        else:
            obj = factory()
        built.append(obj)
        return obj

    try:
        frames = make(
            "camera",
            (lambda: PiCameraSource(width=camera.width, height=camera.height,
                                         rotate=camera.rotate, full_fov=camera.full_fov,
                                         sensor_mode=camera.sensor_mode)) if pi
            else (lambda: OpenCVCameraSource(camera.index, width=camera.width, height=camera.height,
                                                  rotate=camera.rotate)),
            lambda: ScriptedFrameSource([]),
        )
        servo = make(
            "servo",
            (lambda: HardwarePWMServo(neutral_trim=trim)) if pi else LoggingServo,
            LoggingServo,
        )
        buzzer = make("buzzer", _open_buzzer if pi else LoggingBuzzer, LoggingBuzzer)
        dht = make(
            "dht11",
            DHT11Sensor if pi else (lambda: UnavailableSensor("dht11")),
            lambda: UnavailableSensor("dht11"),
        )
        mic = make(
            "mic",
            (lambda: I2SMicSensor("auto")) if pi else (lambda: I2SMicSensor(None)),
            lambda: UnavailableSensor("mic"),
        )
    except Exception:
        for part in reversed(built):
            try:
                part.close()
            except Exception as exc:
                log.warning("cleanup close failed: %s", exc)
        raise
    return Hardware(profile, frames, servo, buzzer, {"dht11": dht, "mic": mic}, errors)
