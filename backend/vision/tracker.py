"""Pan tracker state machine: pure logic, injected clock, no sleeping."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Mapping, Optional

from ..hardware.actuators.pan_motion import TICK_S, WATCHDOG_S
from ..hardware.interfaces import PanCalibration, PanMove

_TRUTHY = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class TrackerConfig:
    stop_deadzone: float = 0.10
    start_deadzone: float = 0.15
    min_pulse_s: float = 0.045
    max_pulse_s: float = 0.085
    max_pose_age_s: float = 0.25
    continuous_start: float = 0.50
    continuous_stop: float = 0.30
    settle_s: float = 0.12
    stop_hold_s: float = 0.50
    lost_hold_s: float = 0.30
    speed: float = 0.08
    smoothing_new: float = 0.65
    invert: bool = False
    pan_calibration: tuple[PanCalibration, PanCalibration] | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "TrackerConfig":
        cfg = cls()
        if "SERVO_INVERT" in env:
            cfg = replace(cfg, invert=env["SERVO_INVERT"].strip().lower() in _TRUTHY)
        if "SERVO_SPEED" in env:
            try:
                speed = float(env["SERVO_SPEED"])
            except (TypeError, ValueError):
                raise ValueError(
                    f"SERVO_SPEED must be a number, got {env['SERVO_SPEED']!r}"
                ) from None
            if not math.isfinite(speed) or speed <= 0:
                raise ValueError(
                    f"SERVO_SPEED must be a finite number > 0, got {env['SERVO_SPEED']!r}"
                )
            cfg = replace(cfg, speed=speed)
        if "SERVO_PAN_LEFT" in env or "SERVO_PAN_RIGHT" in env:
            left = _pan_calibration(env, "SERVO_PAN_LEFT", cfg.speed)
            right = _pan_calibration(env, "SERVO_PAN_RIGHT", cfg.speed)
            cfg = replace(cfg, pan_calibration=(left, right))
        return cfg


def _pan_calibration(env: Mapping[str, str], name: str, max_speed: float) -> PanCalibration:
    try:
        speed, min_rate, max_rate, coast = (float(value) for value in env.get(name, "").split(","))
    except ValueError:
        raise ValueError(f"{name} must contain min_speed,min_rate,max_rate,coast") from None
    if (
        not all(math.isfinite(value) for value in (speed, min_rate, max_rate, coast))
        or not 0 < speed < max_speed <= 1
        or not 0 < min_rate < max_rate
        or not 0 <= coast < 1
    ):
        raise ValueError(f"Invalid {name} calibration for SERVO_SPEED={max_speed}")
    return PanCalibration(speed, min_rate, max_rate, coast)


@dataclass(frozen=True)
class TrackerOutput:
    state: str
    action: str
    speed: float = 0.0
    seconds: float = 0.0
    camera_moving: bool = False
    error: Optional[float] = None
    move: PanMove | None = None


class PanTracker:
    def __init__(self, config: TrackerConfig = TrackerConfig()):
        self.config = config
        self.reset()

    def reset(self) -> None:
        self._state = "IDLE"
        self._smoothed: Optional[float] = None
        self._last_seen: Optional[float] = None
        self._last_capture: float | None = None
        self._continuous_speed = 0.0
        self._last_progress = 0.0
        self._progress_error = 0.0
        self._retry_with_pulse = False
        self._pulse_direction = 0
        self._settle_end = 0.0
        self._brake_until = 0.0
        self._release_pending = False

    def update(
        self, error: Optional[float], now: float, *, captured_at: float | None = None,
        motion_until: float | None = None,
    ) -> TrackerOutput:
        cfg = self.config
        captured = now if captured_at is None else captured_at
        age = now - captured
        if error is not None and (
            not math.isfinite(error)
            or age >= cfg.max_pose_age_s
            or (self._last_capture is not None and captured <= self._last_capture)
        ):
            error = None

        since_pose = math.inf if self._last_seen is None else now - self._last_seen
        # Leave time for the PWM write before the driver timer expires.
        can_renew = error is not None and max(age, since_pose) < cfg.max_pulse_s - 0.01
        if error is not None:
            self._last_capture = captured

        continuous = self._state == "TRACKING"
        moving = self._state == "MOVING"
        calibration = cfg.pan_calibration if motion_until is not None else None
        if moving and (not can_renew or motion_until is None or now >= motion_until):
            return self._stop_continuous(now, trajectory=True)
        if continuous and not can_renew:
            return self._stop_continuous(now)

        settling_move = self._state == "MOVE_SETTLING"
        settling = self._state == "SETTLING" or settling_move
        if settling and captured < self._settle_end:
            if error is not None:
                self._last_seen = now  # presence counts; the error value is ignored
            return TrackerOutput("SETTLING", "none", camera_moving=True)

        if error is None:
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
        if continuous or moving:
            stop = cfg.stop_deadzone if moving else cfg.continuous_stop
            if raw * self._pulse_direction <= stop:
                return self._stop_continuous(now, trajectory=moving)
            if abs(raw) <= self._progress_error - 0.03:
                self._last_progress = now
                self._progress_error = abs(raw)
            elif now - self._last_progress >= 0.30:
                # A mounted servo may stall at the lower tracking speed.
                self._retry_with_pulse = True
                return self._stop_continuous(now, trajectory=moving)
            if moving:
                assert calibration is not None
                return self._move(raw, now, captured, calibration, renew=True)
            return self._track_continuously(raw, smoothed, since_pose)

        if settling:
            # A settled sample across center must re-enter through the start threshold.
            signed_error = raw * self._pulse_direction
            go = signed_error >= cfg.start_deadzone if settling_move else signed_error > cfg.stop_deadzone
        else:
            go = mag >= cfg.start_deadzone and abs(raw) >= cfg.start_deadzone and raw * smoothed > 0

        if go:
            if can_renew and not self._retry_with_pulse:
                self._last_progress = now
                self._progress_error = abs(raw)
                if calibration is not None:
                    cal = calibration[1 if raw > 0 else 0]
                    if abs(raw) - cfg.stop_deadzone >= cal.coast + cal.min_rate * TICK_S:
                        return self._move(raw, now, captured, calibration, renew=False)
                elif min(abs(raw), mag) >= cfg.continuous_start:
                    return self._track_continuously(raw, smoothed, since_pose)
            return self._pulse(smoothed, now)

        if abs(raw) < cfg.start_deadzone:
            self._retry_with_pulse = False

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
        norm = max(0.0, min(1.0, norm))
        seconds = cfg.min_pulse_s + norm ** 2 * (cfg.max_pulse_s - cfg.min_pulse_s)
        self._state = "SETTLING"
        self._settle_end = now + seconds + cfg.settle_s
        self._smoothed = None
        self._retry_with_pulse = False
        return self._drive(e, cfg.speed, seconds)

    def _track_continuously(self, raw: float, smoothed: float, since_pose: float) -> TrackerOutput:
        cfg = self.config
        error = min(abs(raw), abs(smoothed))
        scale = (error - cfg.continuous_stop) / (1.0 - cfg.continuous_stop)
        floor = cfg.speed * 0.50
        target = floor + max(0.0, scale) * cfg.speed * 0.25
        if self._state == "TRACKING":
            self._continuous_speed = min(target, self._continuous_speed + cfg.speed * since_pose / 0.20)
        else:
            self._state = "TRACKING"
            self._continuous_speed = floor
        return self._drive(smoothed, self._continuous_speed, cfg.max_pulse_s)

    def _move(
        self, error: float, now: float, captured_at: float,
        calibration: tuple[PanCalibration, PanCalibration], *, renew: bool,
    ) -> TrackerOutput:
        self._state = "MOVING"
        self._pulse_direction = 1 if error > 0 else -1
        speed = self._pulse_direction * self.config.speed
        if self.config.invert:
            speed = -speed
        command = PanMove(
            speed=speed,
            distance=abs(error) - self.config.stop_deadzone,
            captured_at=captured_at,
            valid_until=now + WATCHDOG_S,
            calibration=calibration[1 if error > 0 else 0],
            renew=renew,
        )
        self._release_pending = False
        return TrackerOutput("TRACKING", "move", camera_moving=True, error=error, move=command)

    def _stop_continuous(self, now: float, *, trajectory: bool = False) -> TrackerOutput:
        self._state = "MOVE_SETTLING" if trajectory else "SETTLING"
        if trajectory:
            self._retry_with_pulse = True
        self._settle_end = now + self.config.settle_s
        self._smoothed = None
        return TrackerOutput("SETTLING", "brake", camera_moving=True)

    def _drive(self, error: float, speed: float, seconds: float) -> TrackerOutput:
        self._pulse_direction = 1 if error > 0 else -1
        speed *= self._pulse_direction
        if self.config.invert:
            speed = -speed
        self._release_pending = False
        return TrackerOutput(
            "TRACKING", "pulse", speed=speed, seconds=seconds,
            camera_moving=True, error=error,
        )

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
