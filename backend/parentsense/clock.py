"""Is the Pi's wall clock trustworthy? Due-by enforcement waits until it is (spec §3.2).

Only ``TimedatectlClock`` reads a clock (``time.monotonic()`` for its 30 s answer cache); the
rest of ParentSense receives ``now`` from its caller.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Protocol

_log = logging.getLogger(__name__)
_CACHE_SECONDS = 30.0
_TIMESYNC_DIR = Path("/run/systemd/timesync")  # present while systemd-timesyncd runs (Raspberry Pi OS)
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
    """Asks systemd whether NTP has synchronised the clock; any failure counts as unsynced.

    systemd-timesyncd (Raspberry Pi OS) touches ``<timesync_dir>/synchronized`` once it has set the
    clock, which ``timedatectl`` does not report reliably there, so that file is checked first.
    Only when the directory is absent (another NTP daemon) is ``timedatectl`` asked.
    """

    def __init__(self, timesync_dir: Path = _TIMESYNC_DIR) -> None:
        self._dir = Path(timesync_dir)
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

    def _query(self) -> bool:
        if (self._dir / "synchronized").exists():
            return True
        if self._dir.exists():  # timesyncd is running and has not synchronised yet
            return False
        return self._ask_timedatectl()

    @staticmethod
    def _ask_timedatectl() -> bool:
        try:
            result = subprocess.run(
                ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except Exception as exc:
            _log.debug("timedatectl failed: %r; the clock counts as unsynced", exc)
            return False
        return result.stdout.strip() == "yes"


def clock_from_env() -> ClockStatus:
    """``PARENTSENSE_ASSUME_CLOCK_SYNCED`` true/1/yes → fixed synced; otherwise ask timedatectl."""
    if os.environ.get("PARENTSENSE_ASSUME_CLOCK_SYNCED", "").strip().lower() in _TRUTHY:
        return FixedClock(True)
    return TimedatectlClock()
