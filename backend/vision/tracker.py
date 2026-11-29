"""Pan tracker state machine: pure logic, injected clock, no sleeping."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Mapping, Optional

_TRUTHY = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class TrackerConfig:
    stop_deadzone: float = 0.10
    start_deadzone: float = 0.15
    command_timeout_s: float = 0.25
    settle_s: float = 0.12
    stop_hold_s: float = 0.50
    lost_hold_s: float = 0.30
    speed: float = 0.08
    min_speed: float | None = None
    smoothing_new: float = 0.65
    invert: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TrackerConfig":
        cfg = cls()
        if "SERVO_INVERT" in env:
            cfg = replace(cfg, invert=env["SERVO_INVERT"].strip().lower() in _TRUTHY)
        for name, field in (("SERVO_SPEED", "speed"), ("SERVO_MIN_SPEED", "min_speed")):
            if name not in env:
                continue
            try:
                speed = float(env[name])
            except ValueError:
                speed = math.nan
            if not math.isfinite(speed) or speed <= 0:
                raise ValueError(f"{name} must be a finite number > 0, got {env[name]!r}")
            if field == "min_speed" and speed > cfg.speed:
                raise ValueError(f"{name} must be at most {cfg.speed}, got {env[name]!r}")
            cfg = replace(cfg, **{field: min(1.0, speed)})
        return cfg


@dataclass(frozen=True)
class TrackerOutput:
    state: str
    action: str
    speed: float = 0.0
    seconds: float = 0.0
    camera_moving: bool = False
    error: Optional[float] = None


class PanTracker:
    def __init__(self, config: TrackerConfig = TrackerConfig()):
        self.config = config
        self.reset()

    def reset(self) -> None:
        self._state = "IDLE"
        self._smoothed: Optional[float] = None
        self._last_seen: Optional[float] = None
        self._direction = 0
        self._command_end = 0.0
        self._settle_end = 0.0
        self._brake_until = 0.0
        self._release_pending = False

    def update(self, error: Optional[float], now: float) -> TrackerOutput:
        cfg = self.config
        if self._state == "SETTLING":
            if now < self._settle_end:
                return TrackerOutput("SETTLING", "none", camera_moving=True)
            self._state = "CENTERED"

        tracking = self._state == "TRACKING"
        if tracking and now >= self._command_end:
            return self._stop_tracking(now)

        if error is None or not math.isfinite(error):
            if tracking:
                return self._stop_tracking(now)
            return self._missing(now)

        raw = max(-1.0, min(1.0, error))
        if (
            self._smoothed is None
            or self._last_seen is None
            or now - self._last_seen > cfg.lost_hold_s
        ):
            smoothed = raw
        else:
            smoothed = cfg.smoothing_new * raw + (1.0 - cfg.smoothing_new) * self._smoothed
        self._smoothed = smoothed
        self._last_seen = now

        mag = abs(smoothed)
        if tracking:
            # Stop on crossing even if the filter still points in the old direction.
            if mag <= cfg.stop_deadzone or raw * self._direction <= cfg.stop_deadzone:
                return self._stop_tracking(now)
            return self._pulse(smoothed, now)
        if mag >= cfg.start_deadzone:
            return self._pulse(smoothed, now)

        if self._state == "CENTERED":
            if self._release_pending and now >= self._brake_until:
                self._release_pending = False
                return TrackerOutput("CENTERED", "release", error=smoothed)
            return TrackerOutput("CENTERED", "none", error=smoothed)

        self._state = "CENTERED"
        self._brake_until = now + cfg.stop_hold_s
        self._release_pending = True
        return TrackerOutput("CENTERED", "brake", error=smoothed)

    def _pulse(self, e: float, now: float) -> TrackerOutput:
        cfg = self.config
        norm = (abs(e) - cfg.stop_deadzone) / (1.0 - cfg.stop_deadzone)
        minimum = cfg.speed / 2 if cfg.min_speed is None else cfg.min_speed
        self._direction = 1 if e > 0 else -1
        speed = self._direction * (minimum + norm * (cfg.speed - minimum))
        if cfg.invert:
            speed = -speed
        self._state = "TRACKING"
        self._command_end = now + cfg.command_timeout_s
        self._release_pending = False
        return TrackerOutput(
            "TRACKING", "pulse", speed=speed, seconds=cfg.command_timeout_s,
            camera_moving=True, error=e,
        )

    def _stop_tracking(self, now: float) -> TrackerOutput:
        self._state = "SETTLING"
        self._settle_end = now + self.config.settle_s
        self._brake_until = now + self.config.stop_hold_s
        self._release_pending = True
        self._smoothed = None
        return TrackerOutput("SETTLING", "brake", camera_moving=True)

    def _missing(self, now: float) -> TrackerOutput:
        cfg = self.config
        if self._last_seen is None:
            return self._idle_tail(now)
        if now - self._last_seen <= cfg.lost_hold_s:
            self._state = "LOST"
            return TrackerOutput("LOST", "none")
        if self._state != "IDLE":
            self._state = "IDLE"
            self._brake_until = now + cfg.stop_hold_s
            self._release_pending = True
            return TrackerOutput("IDLE", "brake")
        return self._idle_tail(now)

    def _idle_tail(self, now: float) -> TrackerOutput:
        if self._release_pending and now >= self._brake_until:
            self._release_pending = False
            return TrackerOutput("IDLE", "release")
        return TrackerOutput("IDLE", "none")
