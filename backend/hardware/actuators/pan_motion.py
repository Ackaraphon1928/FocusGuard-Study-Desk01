"""Speed profile in image error units, using measured rates for the mounted servo."""
from __future__ import annotations

import math
from collections import deque

from backend.hardware.interfaces import PanMove

TICK_S = 0.020
WATCHDOG_S = 0.085
_RAMP_S = 0.20


class PanMotion:
    def __init__(self, command: PanMove):
        self.command = command
        self.speed = 0.0
        self.next_tick = 0.0
        # 16 ticks cover the maximum accepted frame age and the watchdog window.
        self._rates: deque[tuple[float, float]] = deque(maxlen=16)

    def _travel_since(self, captured_at: float, now: float) -> float:
        travel = 0.0
        end = now
        for applied_at, rate in reversed(self._rates):
            travel += rate * max(0.0, end - max(captured_at, applied_at))
            if applied_at <= captured_at:
                break
            end = applied_at
        return travel

    def remaining(self, now: float) -> float:
        command = self.command
        return command.distance - command.calibration.coast - self._travel_since(command.captured_at, now)

    def next_speed(self, now: float) -> float:
        cal = self.command.calibration
        budget = self.remaining(now)
        if budget < cal.min_rate * TICK_S:
            return 0.0

        limit = abs(self.command.speed)
        # shortcut: rates interpolate between two measured speeds, recalibrate if the mount changes.
        slope = (cal.max_rate - cal.min_rate) / (limit - cal.min_speed)
        acceleration = slope * limit / _RAMP_S
        # Fit one tick plus the distance needed to decelerate to the lowest moving speed.
        braking_rate = math.sqrt((acceleration * TICK_S) ** 2 + cal.min_rate ** 2 + 2 * acceleration * budget)
        braking_rate -= acceleration * TICK_S
        braking_speed = cal.min_speed + max(0.0, braking_rate - cal.min_rate) / slope
        ramp_speed = max(cal.min_speed, self.speed + limit * TICK_S / _RAMP_S)
        return min(limit, ramp_speed, braking_speed)

    def applied(self, now: float, speed: float) -> None:
        cal = self.command.calibration
        fraction = (speed - cal.min_speed) / (abs(self.command.speed) - cal.min_speed)
        self._rates.append((now, cal.min_rate + fraction * (cal.max_rate - cal.min_rate)))
        self.speed = speed
        self.next_tick = now + TICK_S
