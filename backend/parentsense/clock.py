"""Is the Pi's wall clock trustworthy? Due-by enforcement waits until it is (spec §3.2).

Only ``TimedatectlClock`` reads a clock (``time.monotonic()`` for its 30 s answer cache); the
rest of ParentSense receives ``now`` from its caller.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Protocol

_CACHE_SECONDS = 30.0
_TRUTHY = frozenset({"true", "1", "yes"})


class ClockStatus(Protocol):
    def synced(self) -> bool: ...


class FixedClock:
    """A clock whose sync state is decided by the caller (demo, tests, ``--assume-synced``)."""

    def __init__(self, synced: bool) -> None:
        self._synced = synced

    def synced(self) -> bool:
        return self._synced

    def set(self, synced: bool) -> None:
        self._synced = synced


class TimedatectlClock:
    """Asks systemd whether NTP has synchronised the clock; any failure counts as unsynced."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = False
        self._expires = float("-inf")

    def synced(self) -> bool:
        with self._lock:
            now = time.monotonic()
            if now >= self._expires:
                self._value = self._query()
                self._expires = now + _CACHE_SECONDS
            return self._value

    @staticmethod
    def _query() -> bool:
        try:
            result = subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except Exception:
            return False
        return result.stdout.strip() == "yes"


def clock_from_env() -> ClockStatus:
    """``PARENTSENSE_ASSUME_CLOCK_SYNCED`` true/1/yes → fixed synced; otherwise ask timedatectl."""
    if os.environ.get("PARENTSENSE_ASSUME_CLOCK_SYNCED", "").strip().lower() in _TRUTHY:
        return FixedClock(True)
    return TimedatectlClock()
