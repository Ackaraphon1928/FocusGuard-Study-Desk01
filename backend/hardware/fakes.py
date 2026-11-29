"""Laptop stand-ins for Pi hardware. Calls are recorded in .calls and logged at DEBUG."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable

from backend.hardware.interfaces import Frame, Reading

log = logging.getLogger("backend.hardware.fakes")


class LoggingBuzzer:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def beep(self, count: int = 1, on_s: float = 0.15, off_s: float = 0.10) -> bool:
        self.calls.append(("beep", count, on_s, off_s))
        log.debug("buzzer beep count=%s on=%s off=%s", count, on_s, off_s)
        return True

    def off(self) -> None:
        self.calls.append(("off",))
        log.debug("buzzer off")

    def close(self) -> None:
        self.calls.append(("close",))
        log.debug("buzzer close")


class LoggingServo:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.calls: list[tuple[object, ...]] = []
        self.busy_until = 0.0
        self.estimated_angle_deg = 0.0  # estimate only: sum(speed * seconds * 360)

    def pulse(self, speed: float, seconds: float) -> None:
        self.calls.append(("pulse", speed, seconds))
        self.busy_until = self._clock() + seconds
        self.estimated_angle_deg += speed * seconds * 360
        log.debug("servo pulse speed=%s seconds=%s", speed, seconds)

    def brake(self) -> None:
        self.calls.append(("brake",))
        self.busy_until = min(self.busy_until, self._clock())
        log.debug("servo brake")

    def release(self) -> None:
        self.calls.append(("release",))
        self.busy_until = min(self.busy_until, self._clock())
        log.debug("servo release")

    def close(self) -> None:
        self.release()


class UnavailableSensor:
    min_interval_s = 1.0

    def __init__(self, name: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self._clock = clock

    def read(self) -> Reading:
        return Reading({}, self._clock(), False, "not present in this profile")

    def close(self) -> None:
        pass


class ScriptedFrameSource:
    def __init__(self, frames: list[Frame | None]):
        self._frames = list(frames)
        self._i = 0
        self.closed = False

    def read(self) -> Frame | None:
        if self._i >= len(self._frames):
            return None
        f = self._frames[self._i]
        self._i += 1
        return f

    def close(self) -> None:
        self.closed = True
