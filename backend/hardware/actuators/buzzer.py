"""PWM buzzer on BCM24. beep() is non-blocking; close() leaves it silent."""
from __future__ import annotations

import importlib
import threading
from typing import Protocol, TypeVar, cast

N = TypeVar("N", int, float)


class _Output(Protocol):
    """The slice of gpiozero.PWMOutputDevice used here."""

    value: float

    def close(self) -> None: ...


def _clamp(v: N, lo: N, hi: N) -> N:
    return max(lo, min(hi, v))


class PWMBuzzer:
    DUTY = 0.5

    def __init__(self, output: _Output | None = None, max_beeps: int = 5, frequency: int = 2500):
        self._output = output
        self.max_beeps = max_beeps
        self.frequency = frequency
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._closed = False

    def _out(self) -> _Output:
        if self._output is None:
            gpiozero = importlib.import_module("gpiozero")  # Pi only; lazy
            self._output = cast(
                _Output, gpiozero.PWMOutputDevice(24, frequency=self.frequency, initial_value=0.0)
            )
        return self._output

    def open(self) -> None:
        """Open the GPIO output now, so a missing driver or pin fails at build time."""
        with self._lock:
            self._out()

    def beep(self, count: int = 1, on_s: float = 0.15, off_s: float = 0.10) -> bool:
        count = int(_clamp(count, 1, self.max_beeps))
        on_s = _clamp(on_s, 0.02, 0.5)
        off_s = _clamp(off_s, 0.02, 0.5)
        with self._lock:
            if self._closed:
                return False
            if self._thread is not None and self._thread.is_alive():
                return False
            out = self._out()
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._play, args=(out, count, on_s, off_s), name="buzzer", daemon=True
            )
            self._thread.start()
            return True

    def _play(self, out: _Output, count: int, on_s: float, off_s: float) -> None:
        completed = False
        try:
            for _ in range(count):
                out.value = self.DUTY
                if self._stop.wait(on_s):
                    break
                out.value = 0.0
                if self._stop.wait(off_s):
                    break
            else:
                completed = True
        finally:
            if not completed:
                try:
                    out.value = 0.0  # interrupted or failed: leave silent
                except Exception:
                    pass

    def _off_locked(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)
        if self._output is not None:
            self._output.value = 0.0

    def off(self) -> None:
        with self._lock:
            self._off_locked()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._off_locked()
            if self._output is not None:
                self._output.close()
