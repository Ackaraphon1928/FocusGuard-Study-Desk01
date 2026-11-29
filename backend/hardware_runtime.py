"""In-process owner of the Pi hardware: sensor workers, status and lifecycle."""
from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from backend.models import AUDIO_SOURCE, ENVIRONMENT_SOURCE, HardwareSnapshot, PartStatus
from backend.vision.tracker import PanTracker, TrackerConfig

if TYPE_CHECKING:
    from backend.engine import FocusGuardEngine
    from backend.hardware.factory import Hardware
    from backend.hardware.interfaces import Buzzer, PanServo, Reading
    from backend.hardware.worker import SensorWorker

log = logging.getLogger(__name__)

# Every factory part except the camera, whose status belongs to the vision service.
PART_NAMES = ("servo", "buzzer", "dht11", "mic")
# Which engine source each sensor feeds, and the reading values it forwards.
_SENSOR_FEEDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "dht11": (ENVIRONMENT_SOURCE, ("temperature_c", "humidity_percent")),
    "mic": (AUDIO_SOURCE, ("noise_dbfs",)),
}
# A running sensor is reported unavailable after this many failed reads in a row.
SENSOR_FAILURE_LIMIT = 3
_TRUTHY = {"1", "true", "yes", "on"}


class HardwareRuntime:
    def __init__(
        self,
        hardware: Hardware | None,
        *,
        tracking: bool,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        import_error: str | None = None,
        tracker_config: TrackerConfig | None = None,
        profile: str | None = None,
    ) -> None:
        self._hardware = hardware
        self._clock = clock
        self._wall = wall
        self._import_error = import_error
        self._profile = hardware.profile if hardware is not None else (profile or "none")
        self._workers: dict[str, SensorWorker] = {}
        self._seen: dict[str, float] = {}  # captured_at of the last reading pumped
        self._open = False
        self._running = False
        self._mode_lock = threading.Lock()  # sync_mode runs from the loop thread and /api/mode
        self._tracking = False
        self.tracker: PanTracker | None = None
        if hardware is None:
            return
        from backend.hardware.fakes import LoggingServo
        from backend.hardware.worker import SensorWorker

        self._workers = {name: SensorWorker(sensor, clock) for name, sensor in hardware.sensors.items()}
        self._tracking = tracking and "servo" not in hardware.errors and not isinstance(hardware.servo, LoggingServo)
        if self._tracking:
            self.tracker = PanTracker(tracker_config or TrackerConfig())

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> HardwareRuntime:
        if env.get("HARDWARE_PROFILE") == "none":
            return cls(None, tracking=False, profile="none")
        tracker_config = TrackerConfig.from_env(env)
        try:
            from backend.hardware.factory import build_hardware, detect_profile

            profile = detect_profile(env)
            hardware = build_hardware(profile, env, skip={"camera"}, tolerant=True)
        except ImportError as exc:
            message = str(exc) or type(exc).__name__
            log.warning("hardware layer unavailable: %s", message)
            return cls(None, tracking=False, import_error=message, profile=env.get("HARDWARE_PROFILE") or "unknown")
        tracking = env.get("PAN_TRACKING")
        if tracking is None or tracking.strip() == "":
            wanted = hardware.profile == "pi" and "servo" not in hardware.errors
        elif tracking.strip() in ("0", "1"):
            wanted = tracking.strip() == "1"
        else:
            hardware.close()
            raise ValueError(f"PAN_TRACKING must be 0 or 1, got {tracking!r}")
        return cls(hardware, tracking=wanted, tracker_config=tracker_config)

    # -- parts ---------------------------------------------------------------

    @property
    def profile(self) -> str:
        return self._profile

    @property
    def servo(self) -> PanServo | None:
        return None if self._hardware is None else self._hardware.servo

    @property
    def buzzer(self) -> Buzzer | None:
        return None if self._hardware is None else self._hardware.buzzer

    @property
    def workers(self) -> Mapping[str, SensorWorker]:
        return self._workers

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        """Allow workers to run; they only start while the engine is in hardware mode."""
        self._open = self._hardware is not None

    def sync_mode(self, mode: str) -> None:
        """Run the sensor workers only in hardware mode."""
        with self._mode_lock:
            want = self._open and mode == "hardware"
            if want == self._running:
                return
            self._running = want
            for worker in self._workers.values():
                if want:
                    worker.start()
                else:
                    worker.stop()
            if not want:
                self._seen.clear()

    def stop(self) -> None:
        with self._mode_lock:
            self._open = False
        self.sync_mode("stopped")
        if self._hardware is not None:
            self.buzzer_off()
            self._hardware.close()

    def buzzer_off(self) -> None:
        buzzer = self.buzzer
        if buzzer is None:
            return
        try:
            buzzer.off()
        except Exception as exc:  # noqa: BLE001 - leaving hardware mode must not fail
            log.warning("buzzer off failed: %s", exc)

    # -- engine feed ---------------------------------------------------------

    def pump(self, engine: FocusGuardEngine, now: float) -> bool:
        """Feed each new sensor reading to the engine once; hardware mode only."""
        if self._hardware is None:
            return False
        fed = False
        with engine.lock:
            if engine.mode != "hardware":
                return False
            for name, worker in self._workers.items():
                reading = worker.latest()
                if reading is None or not reading.ok or self._seen.get(name) == reading.captured_at:
                    continue
                self._seen[name] = reading.captured_at
                if self._clock() - reading.captured_at > engine.settings.sensor_stale_seconds:
                    continue  # a reading kept across a mode switch is never re-ingested as fresh
                source, keys = _SENSOR_FEEDS[name]
                try:
                    engine.ingest_internal(
                        source,
                        {key: reading.values.get(key) for key in keys},
                        now,
                        captured=self._captured_epoch(reading),
                    )
                except ValueError as exc:
                    log.warning("engine rejected %s reading: %s", name, exc)
                    continue
                fed = True
        return fed

    def _captured_epoch(self, reading: Reading) -> float:
        return self._wall() - (self._clock() - reading.captured_at)

    # -- status --------------------------------------------------------------

    def snapshot(self) -> HardwareSnapshot:
        return {
            "profile": self._profile,
            "parts": {name: self._part_status(name) for name in PART_NAMES},
            "tracking": {"enabled": self._tracking},
        }

    def _part_status(self, name: str) -> PartStatus:
        hardware = self._hardware
        if hardware is None:
            if self._import_error is not None:
                return {"status": "unavailable", "error": self._import_error}
            return {"status": "disabled", "error": None}
        if name in hardware.errors:
            return {"status": "unavailable", "error": hardware.errors[name] or f"{name} failed to initialise"}
        from backend.hardware.fakes import LoggingBuzzer, LoggingServo, UnavailableSensor

        part: object = {
            "servo": hardware.servo,
            "buzzer": hardware.buzzer,
        }.get(name) or hardware.sensors.get(name)
        if isinstance(part, (LoggingServo, LoggingBuzzer, UnavailableSensor)):
            return {"status": "stand_in", "error": None}
        worker = self._workers.get(name)
        if worker is not None and self._running:
            health = worker.health()
            failures = health["consecutive_failures"]
            never_read = health["age_s"] is None
            if isinstance(failures, int) and failures > 0 and (never_read or failures >= SENSOR_FAILURE_LIMIT):
                error = health["last_error"]
                return {"status": "unavailable", "error": error if isinstance(error, str) else "read failed"}
        return {"status": "ok", "error": None}
