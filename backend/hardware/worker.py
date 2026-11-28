"""SensorWorker: one background thread per sensor, keeps the last good reading."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from backend.hardware.interfaces import Reading, Sensor


log = logging.getLogger(__name__)


class SensorWorker:
    def __init__(self, sensor: Sensor, clock: Callable[[], float] = time.monotonic):
        self._sensor = sensor
        self._clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._latest: Reading | None = None
        self._last_ok = False
        self._failures = 0
        self._last_error: str | None = None

    def poll_once(self) -> Reading:
        try:
            reading = self._sensor.read()
        except Exception as e:  # noqa: BLE001 - any driver error is a failed read
            reading = Reading(values={}, captured_at=self._clock(), ok=False, error=str(e) or type(e).__name__)
        first_failure = recovered = False
        with self._lock:
            self._last_ok = reading.ok
            if reading.ok:
                recovered = self._failures > 0
                self._latest = reading
                self._failures = 0
                self._last_error = None
            else:
                first_failure = self._failures == 0
                self._failures += 1
                self._last_error = reading.error or "read failed"
        # Log transitions only, so a dead sensor does not flood the log.
        if first_failure:
            log.warning("%s read failing: %s", self._sensor.name, reading.error or "read failed")
        elif recovered:
            log.info("%s read recovered", self._sensor.name)
        return reading

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"sensor-{self._sensor.name}", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(self._sensor.min_interval_s)

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def latest(self) -> Reading | None:
        with self._lock:
            return self._latest

    def fresh(self, max_age_s: float, now: float | None = None) -> Reading | None:
        reading = self.latest()
        if reading is None:
            return None
        if now is None:
            now = self._clock()
        return reading if now - reading.captured_at <= max_age_s else None

    def health(self) -> dict[str, object]:
        with self._lock:
            latest = self._latest
            age = None if latest is None else self._clock() - latest.captured_at
            return {
                "ok": self._last_ok,
                "consecutive_failures": self._failures,
                "last_error": self._last_error,
                "age_s": age,
            }
