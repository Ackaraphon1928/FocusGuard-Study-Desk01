"""Hardware PWM servo (continuous rotation) via sysfs. pulse() is non-blocking."""
from __future__ import annotations

import glob
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from typing import Protocol

from backend.hardware.interfaces import PanMove

from .pan_motion import PanMotion, TICK_S, WATCHDOG_S

_PERIOD_NS = "20000000"  # 50 Hz
log = logging.getLogger(__name__)


def find_pwm_chip(sysfs_root: str = "/sys/class/pwm") -> str:
    chips = sorted(glob.glob(os.path.join(sysfs_root, "pwmchip*")))
    if not chips:
        raise RuntimeError(
            f"No pwmchip found under {sysfs_root}. Enable dtoverlay=pwm,pin=13,func=4 and reboot."
        )
    for c in chips:
        if "1f00098000.pwm" in os.path.realpath(os.path.join(c, "device")):
            return c
    return chips[0]


class _Cancellable(Protocol):
    def cancel(self) -> None: ...


Schedule = Callable[[float, Callable[[], None]], _Cancellable]


def _timer_schedule(delay_s: float, fn: Callable[[], None]) -> _Cancellable:
    t = threading.Timer(delay_s, fn)
    t.daemon = True
    t.start()
    return t


_PERMISSION_RETRIES = 20
_PERMISSION_RETRY_S = 0.05


class HardwarePWMServo:
    def __init__(
        self,
        channel: int = 1,
        sysfs_root: str = "/sys/class/pwm",
        min_pw_us: int = 500,
        max_pw_us: int = 2500,
        neutral_trim: float = 0.0,
        schedule: Schedule | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.min_ns = min_pw_us * 1000
        self.max_ns = max_pw_us * 1000
        self.mid_ns = (self.min_ns + self.max_ns) // 2
        self.half_span_ns = (self.max_ns - self.min_ns) // 2
        self.neutral_trim = neutral_trim
        self._schedule = schedule or _timer_schedule
        self._clock = clock
        self._lock = threading.Lock()
        self._pending: _Cancellable | None = None
        self._motion: PanMotion | None = None
        self._gen = 0
        self._enabled = False
        self._closed = False
        self._busy_until = 0.0

        chip = find_pwm_chip(sysfs_root)
        self.pwm_dir = os.path.join(chip, f"pwm{channel}")
        if not os.path.exists(self.pwm_dir):
            with open(os.path.join(chip, "export"), "w") as f:
                f.write(str(channel))
            for _ in range(20):
                if os.path.exists(os.path.join(self.pwm_dir, "period")):
                    break
                time.sleep(0.025)
            else:
                raise RuntimeError(
                    f"PWM channel did not appear after export: {self.pwm_dir}/period"
                )
        # Right after export, udev may not have granted access yet (first boot).
        try:
            self._write_after_export("enable", "0")
        except OSError:
            pass
        self._write_after_export("period", _PERIOD_NS)

    def _write_after_export(self, attr: str, data: str) -> None:
        """Write, retrying PermissionError for about a second while udev applies permissions."""
        for _ in range(_PERMISSION_RETRIES):
            try:
                self._write(attr, data)
                return
            except PermissionError:
                time.sleep(_PERMISSION_RETRY_S)
        self._write(attr, data)

    @property
    def busy_until(self) -> float:
        return self._busy_until

    def _write(self, attr: str, data: str) -> None:
        with open(os.path.join(self.pwm_dir, attr), "w") as f:
            f.write(data)

    def duty_ns(self, speed: float) -> int:
        s = max(-1.0, min(1.0, speed))
        return int(self.mid_ns + s * self.half_span_ns)

    def _cancel_pending(self) -> None:
        # caller holds the lock
        self._gen += 1
        self._motion = None
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None

    def _brake_locked(self) -> None:
        self._write("duty_cycle", str(self.duty_ns(self.neutral_trim)))
        self._busy_until = min(self._busy_until, self._clock())

    def _drive_locked(self, speed: float) -> None:
        self._write("duty_cycle", str(self.duty_ns(self.neutral_trim + speed)))
        if not self._enabled:
            self._write("enable", "1")
            self._enabled = True

    def pulse(self, speed: float, seconds: float) -> None:
        with self._lock:
            if self._closed:
                return
            self._cancel_pending()
            try:
                self._drive_locked(speed)
                self._busy_until = self._clock() + seconds
                gen = self._gen
                self._pending = self._schedule(seconds, lambda: self._scheduled_brake(gen))
            except BaseException:
                self._safe_disable()
                raise

    def move(self, command: PanMove) -> None:
        with self._lock:
            if self._closed:
                return
            now = self._clock()
            previous_deadline = self._busy_until
            try:
                motion = self._motion
                if command.renew:
                    if motion is None:
                        return
                    if now >= self._busy_until or command.speed != motion.command.speed:
                        self._cancel_pending()
                        self._brake_locked()
                        return
                    if command.captured_at <= motion.command.captured_at:
                        return
                    motion.command = command
                else:
                    self._cancel_pending()
                    motion = PanMotion(command)
                    self._motion = motion

                self._busy_until = min(command.valid_until, now + WATCHDOG_S)
                if (
                    self._busy_until <= now
                    or motion.remaining(now) < command.calibration.min_rate * TICK_S
                ):
                    self._cancel_pending()
                    self._brake_locked()
                elif not command.renew:
                    self._motion_tick_locked(motion, now)
                elif self._busy_until < previous_deadline and self._pending is not None:
                    self._pending.cancel()
                    self._gen += 1
                    self._motion_tick_locked(motion, now)
            except BaseException:
                self._cancel_pending()
                self._safe_disable()
                raise

    def _motion_tick_locked(self, motion: PanMotion, now: float) -> None:
        if now >= self._busy_until:
            self._cancel_pending()
            self._brake_locked()
            return
        if now >= motion.next_tick:
            speed = motion.next_speed(now)
            if speed == 0.0:
                self._cancel_pending()
                self._brake_locked()
                return
            self._drive_locked(math.copysign(speed, motion.command.speed))
            motion.applied(self._clock(), speed)
        delay = max(0.0, min(motion.next_tick, self._busy_until) - self._clock())
        gen = self._gen
        self._pending = self._schedule(delay, lambda: self._scheduled_motion(gen))

    def _scheduled_motion(self, gen: int) -> None:
        with self._lock:
            if self._closed or gen != self._gen or self._motion is None:
                return
            self._pending = None
            try:
                self._motion_tick_locked(self._motion, self._clock())
            except Exception:
                self._cancel_pending()
                self._safe_disable()
                log.exception("Pan trajectory failed")

    def _safe_disable(self) -> None:
        # caller holds the lock; best effort, never raises
        self._enabled = False
        try:
            self._write("enable", "0")
            self._busy_until = min(self._busy_until, self._clock())
        except Exception:
            pass

    def _scheduled_brake(self, gen: int) -> None:
        with self._lock:
            if self._closed or gen != self._gen:
                return
            self._pending = None
            try:
                self._brake_locked()
            except Exception:
                self._safe_disable()

    def brake(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._cancel_pending()
            try:
                self._brake_locked()
            except OSError:
                self._safe_disable()
                raise

    def release(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._release_locked()

    def _release_locked(self) -> None:
        self._cancel_pending()
        self._write("enable", "0")
        self._enabled = False
        self._busy_until = min(self._busy_until, self._clock())

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._release_locked()
            self._closed = True
