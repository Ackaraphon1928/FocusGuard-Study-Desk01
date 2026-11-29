"""DHT11 temperature/humidity sensor with retry on transient checksum/timing errors."""
from __future__ import annotations

import importlib
import time
from typing import Callable, Protocol, cast

from backend.hardware.interfaces import Reading

_NO_VALUES = {"temperature_c": None, "humidity_percent": None}


class _Device(Protocol):
    """The slice of adafruit_dht.DHT11 used here."""

    @property
    def temperature(self) -> float | None: ...

    @property
    def humidity(self) -> float | None: ...

    def exit(self) -> None: ...


class DHT11Sensor:
    name = "dht11"
    min_interval_s = 2.0

    def __init__(self, device: _Device | None = None, tries: int = 3, retry_gap_s: float = 0.25,
                 sleep: Callable[[float], None] = time.sleep):
        self._device = device
        self._tries = tries
        self._retry_gap_s = retry_gap_s
        self._sleep = sleep

    def _create_device(self) -> _Device:
        adafruit_dht = importlib.import_module("adafruit_dht")  # Pi-only
        board = importlib.import_module("board")  # Pi-only

        return cast(_Device, adafruit_dht.DHT11(board.D4, use_pulseio=False))

    def _fail(self, error: str | None) -> Reading:
        return Reading(values=dict(_NO_VALUES), captured_at=time.monotonic(), ok=False, error=error)

    def read(self) -> Reading:
        if self._device is None:
            try:
                self._device = self._create_device()
            except Exception as e:
                return self._fail(str(e))
        last_error: str | None = None
        for attempt in range(self._tries):
            try:
                temp_c = self._device.temperature
                humidity = self._device.humidity
                if temp_c is not None and humidity is not None:
                    return Reading(
                        values={"temperature_c": round(float(temp_c), 1),
                                "humidity_percent": round(float(humidity), 1)},
                        captured_at=time.monotonic(),
                        ok=True,
                    )
                last_error = "no value"
                if attempt < self._tries - 1:
                    self._sleep(self._retry_gap_s)
            except RuntimeError as e:
                last_error = str(e)
                if attempt < self._tries - 1:
                    self._sleep(self._retry_gap_s)
            except Exception as e:
                return self._fail(str(e))
        return self._fail(last_error)

    def close(self) -> None:
        if self._device is not None:
            self._device.exit()
