"""I2S microphone sensor reporting noise level in dBFS."""
from __future__ import annotations

import importlib
import logging
import os
import re
import time
from typing import Callable, TypedDict, cast

import numpy as np

from backend.hardware.interfaces import Reading

log = logging.getLogger(__name__)

_I2S_PATTERN = re.compile(r"i2s|snd_rpi|adau|googlevoicehat|voicehat|sndrpi")


class InputDevice(TypedDict, total=False):
    """The sounddevice.query_devices() fields used here."""

    name: str
    max_input_channels: int


def compute_dbfs(samples: np.ndarray) -> tuple[float, float]:
    """Return (rms, dbfs) of the strongest channel after DC removal. samples: (n, channels)."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    x = x - x.mean(axis=0)
    rms = float(np.sqrt(np.mean(x**2, axis=0)).max())
    return round(rms, 6), round(float(20 * np.log10(rms + 1e-9)), 2)


def find_input_device(devices: list[InputDevice], override: str | None) -> int | None:
    """Pick an input device index: numeric override, name-substring override, else I2S name match.

    A name override that matches no input device raises RuntimeError."""
    if override:
        override = override.strip()
        if override.isdigit():
            return int(override)
        needle = override.lower()
        for idx, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0 and needle in dev.get("name", "").lower():
                return idx
        raise RuntimeError(f"MIC_DEVICE {override!r} matches no input device; run: python -m sounddevice")
    for idx, dev in enumerate(devices):
        if dev.get("max_input_channels", 0) > 0 and _I2S_PATTERN.search(dev.get("name", "").lower()):
            return idx
    return None


def _default_recorder(frames: int, rate: int, channels: int, device: int | str | None) -> np.ndarray:
    sd = importlib.import_module("sounddevice")  # lazy: never touch PortAudio at import time

    rec = sd.rec(frames, samplerate=rate, channels=channels, dtype="float32", device=device)
    sd.wait()
    return cast(np.ndarray, rec)


def _default_lister() -> list[InputDevice]:
    sd = importlib.import_module("sounddevice")

    return [cast(InputDevice, dict(d)) for d in sd.query_devices()]


class I2SMicSensor:
    name = "mic"
    min_interval_s = 0.0

    def __init__(
        self,
        device: int | str | None = "auto",
        rate: int = 48000,
        seconds: float = 1.0,
        channels: int = 2,
        recorder: Callable[[int, int, int, int | str | None], np.ndarray] | None = None,
        device_lister: Callable[[], list[InputDevice]] | None = None,
    ) -> None:
        self._device = device
        self._rate = rate
        self._seconds = seconds
        self._channels = channels
        self._recorder = recorder or _default_recorder
        self._lister = device_lister or _default_lister
        self.device_index: int | None = device if isinstance(device, int) else None
        self.device_name: str | None = None

    def _resolve_device(self) -> int | str | None:
        if self._device == "auto":
            devices = self._lister()  # errors (incl. bad MIC_DEVICE) surface as a not-ok reading
            idx = find_input_device(devices, os.getenv("MIC_DEVICE"))
            if idx is None:
                idx = self._default_index(devices)
                log.warning("no I2S input device matched; using PortAudio default %r (#%s)",
                            self.device_name, idx)
                self._device = None  # let PortAudio choose
            else:
                self._device = idx
                self.device_name = devices[idx].get("name") if idx < len(devices) else None
            self.device_index = idx
        return self._device

    def _default_index(self, devices: list[InputDevice]) -> int | None:
        try:
            sd = importlib.import_module("sounddevice")  # lazy

            idx = sd.default.device[0]
        except Exception:
            log.debug("could not look up the PortAudio default device", exc_info=True)
            return None
        if isinstance(idx, int) and 0 <= idx < len(devices):
            self.device_name = devices[idx].get("name")
            return idx
        return None

    def read(self) -> Reading:
        now = time.monotonic()
        try:
            device = self._resolve_device()
            rec = self._recorder(int(self._rate * self._seconds), self._rate, self._channels, device)
            if np.asarray(rec).size == 0:
                raise RuntimeError("empty recording")
            rms, dbfs = compute_dbfs(rec)
            if not (np.isfinite(rms) and np.isfinite(dbfs)):
                raise RuntimeError("non-finite recording")
            return Reading({"noise_dbfs": dbfs, "noise_rms": rms}, now, True)
        except Exception as e:
            return Reading({"noise_dbfs": None, "noise_rms": None}, now, False, str(e))

    def close(self) -> None:
        pass
