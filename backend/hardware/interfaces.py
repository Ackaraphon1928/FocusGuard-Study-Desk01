"""Shared hardware interfaces. Missing data is None, never 0. close() leaves outputs off."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np


@dataclass(frozen=True)
class Reading:
    values: dict[str, float | None]
    captured_at: float  # time.monotonic() of the read
    ok: bool
    error: str | None = None


@dataclass(frozen=True)
class Frame:
    image: np.ndarray  # RGB, never leaves the process
    captured_at: float
    lux_estimate: float | None  # Picamera2 "Lux" metadata; None on OpenCV


class Sensor(Protocol):
    name: str
    min_interval_s: float

    def read(self) -> Reading: ...  # may block; called only from its SensorWorker thread

    def close(self) -> None: ...


class FrameSource(Protocol):
    def read(self) -> Frame | None: ...

    def close(self) -> None: ...


class PanServo(Protocol):
    def pulse(self, speed: float, seconds: float) -> None: ...  # non-blocking

    def brake(self) -> None: ...  # drive neutral (active stop)

    def release(self) -> None: ...  # PWM off

    @property
    def busy_until(self) -> float: ...  # monotonic time the current pulse ends

    def close(self) -> None: ...


@dataclass(frozen=True)
class PanCalibration:
    min_speed: float
    min_rate: float
    max_rate: float
    coast: float


@dataclass(frozen=True)
class PanMove:
    speed: float  # signed speed cap
    distance: float  # remaining image error above the stop threshold at capture
    captured_at: float
    valid_until: float
    calibration: PanCalibration
    renew: bool


@runtime_checkable
class TrajectoryPanServo(PanServo, Protocol):
    def move(self, command: PanMove) -> None: ...


class Buzzer(Protocol):
    def beep(self, count: int = 1, on_s: float = 0.15, off_s: float = 0.10) -> bool: ...  # non-blocking, bounded; False if not started

    def off(self) -> None: ...

    def close(self) -> None: ...
