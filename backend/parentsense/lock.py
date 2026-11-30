"""The window lock (spec §3, §8.2): while an assignment runs, the desk's engine settings are fixed.

The desk is locked from ``ACTIVE`` through ``PAUSED`` and ``HANDIN_PENDING`` (the hand-in is still
part of the window) until the item reaches a state that ends the window. A refused route counts as a
``lock_violation`` second in the evidence ledger. ``COMFORT_FIELDS`` are the settings a student may
still change during a window; they never alter what counts as on-task.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Final

from .lifecycle import AssignmentManager

__all__ = ["COMFORT_FIELDS", "SETTINGS_ROUTE", "Locked", "WindowLock"]

SETTINGS_ROUTE: Final = "PATCH /api/settings"

# §8.2 Comfort list; names match ``backend.models.Settings`` fields.
COMFORT_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "posture_warning_seconds",
        "lean_warning_seconds",
        "noise_warning_seconds",
        "environment_warning_seconds",
        "warm_warning_c",
        "warning_cooldown_seconds",
        "break_interval_minutes",
        "eye_break_interval_minutes",
        "break_duration_seconds",
        "noise_warning_dbfs",
        "quiet_dbfs",
        "adaptive_reminders",
        "buzzer_enabled",
    }
)


class Locked(Exception):
    """A lock-guarded route was called while an assignment window is open."""

    def __init__(self, route: str) -> None:
        super().__init__(f"{route} is locked during an assignment")
        self.route = route


class WindowLock:
    def __init__(self, manager: AssignmentManager) -> None:
        self._manager = manager

    def locked(self) -> bool:
        return self._manager.locking() is not None

    def check(self, route: str, now: datetime) -> None:
        """Raise ``Locked`` (and record a lock violation) when an assignment window is open."""
        if self._manager.locking() is None:
            return
        self._manager.record_lock_violation(now, route)
        raise Locked(route)

    def check_settings_patch(self, changes: Mapping[str, object], now: datetime) -> None:
        """Like ``check`` for ``PATCH /api/settings``, but a patch of Comfort fields only passes."""
        if COMFORT_FIELDS.issuperset(changes):
            return
        self.check(SETTINGS_ROUTE, now)
