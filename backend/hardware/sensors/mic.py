"""I2S microphone sensor reporting noise level in dBFS."""
from __future__ import annotations

import importlib
import logging
import os
import re
import time
from typing import Callable, Protocol, TypedDict, cast

import numpy as np

from backend.hardware.interfaces import Reading

log = logging.getLogger(__name__)

_I2S_PATTERN = re.compile(r"i2s|snd_rpi|adau|googlevoicehat|voicehat|sndrpi")


class _InputStream(Protocol):
    """The sounddevice.InputStream methods used here."""

    def start(self) -> None: ...

    def read(self, frames: int) -> tuple[np.ndarray, bool]: ...

    def stop(self) -> None: ...

    def close(self) -> None: ...


class InputDevice(TypedDict, total=False):
    """The sounddevice.query_devices() fields used here."""

    name: str
    max_input_channels: int


HIGHPASS_HZ = 100.0  # below this is MEMS drift/settling, not room noise
SETTLE_S = 0.5  # INMP441 output after a stream (re)start is a power-up transient


def compute_dbfs(samples: np.ndarray, rate: int = 48000, highpass_hz: float = HIGHPASS_HZ) -> tuple[float, float]:
    """Return (rms, dbfs) of the strongest channel above `highpass_hz`. samples: (n, channels).

    Removing only the mean leaves the INMP441's sub-50 Hz drift in the level (measured on the
    Pi: about 15 dB above the high-passed level in a quiet room), so each channel is linearly
    detrended, Hann-windowed and high-passed in the frequency domain; the RMS comes from the
    remaining bins by Parseval with the window's power corrected."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n = x.shape[0]
    if n < 2:
        x = x - x.mean(axis=0)
        rms = float(np.sqrt(np.mean(x**2, axis=0)).max()) if n else 0.0
        return round(rms, 6), round(float(20 * np.log10(rms + 1e-9)), 2)
    t = np.arange(n, dtype=np.float64)
    t -= t.mean()
    x = x - x.mean(axis=0)
    x = x - np.outer(t, (t @ x) / (t @ t))  # linear detrend
    w = np.hanning(n)
    spec = np.abs(np.fft.rfft(x * w[:, None], axis=0)) ** 2
    spec[: int(np.ceil(highpass_hz * n / rate))] = 0.0
    spec[1 : (n + 1) // 2] *= 2.0  # one-sided -> full spectrum (DC and Nyquist counted once)
    power = spec.sum(axis=0) / (n * float(w @ w))
    rms = float(np.sqrt(power).max())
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


class StreamRecorder:
    """Keeps one PortAudio input stream open across reads.

    The I2S clock stops when no stream is open, so every new stream wakes the mic and the
    first ~0.5 s is a power-up transient (measured 12-18 dB louder than the settled level).
    The stream is opened once, `settle_s` is discarded, and later reads continue it. Any
    error closes the stream so the next read reopens and settles again."""

    def __init__(self, settle_s: float = SETTLE_S) -> None:
        self._settle_s = settle_s
        self._stream: _InputStream | None = None
        self._key: tuple[int, int, int | str | None] | None = None

    def __call__(self, frames: int, rate: int, channels: int, device: int | str | None) -> np.ndarray:
        key = (rate, channels, device)
        try:
            if self._stream is None or self._key != key:
                self.close()
                self._open(rate, channels, device)
                self._key = key
            stream = self._stream
            assert stream is not None
            data, overflowed = stream.read(frames)
            if overflowed:
                log.debug("mic input overflow; level uses the buffered samples")
            return np.asarray(data)
        except Exception:
            self.close()
            raise

    def _open(self, rate: int, channels: int, device: int | str | None) -> None:
        sd = importlib.import_module("sounddevice")  # lazy: never touch PortAudio at import time

        stream = cast(_InputStream, sd.InputStream(samplerate=rate, channels=channels,
                                                   dtype="float32", device=device))
        self._stream = stream
        stream.start()
        settle = int(rate * self._settle_s)
        if settle > 0:
            stream.read(settle)

    def close(self) -> None:
        stream, self._stream, self._key = self._stream, None, None
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            log.debug("mic stream stop failed", exc_info=True)
        try:
            stream.close()
        except Exception:
            log.debug("mic stream close failed", exc_info=True)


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
        self._recorder = recorder or StreamRecorder()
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
            rms, dbfs = compute_dbfs(rec, self._rate)
            if not (np.isfinite(rms) and np.isfinite(dbfs)):
                raise RuntimeError("non-finite recording")
            return Reading({"noise_dbfs": dbfs, "noise_rms": rms}, now, True)
        except Exception as e:
            return Reading({"noise_dbfs": None, "noise_rms": None}, now, False, str(e))

    def close(self) -> None:
        closer = getattr(self._recorder, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:
                log.debug("mic recorder close failed", exc_info=True)
