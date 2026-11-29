"""Desk presence: chair-over-camera fusion and the occupancy bookkeeping.

The tracker holds no lock and never reads the clock. The engine calls it under
its own lock and passes ``now``. Session decisions (auto-start, pause, the
absence timeout) stay with the caller, which reads ``absent_for``.

Without chair data, presence rests on one confident, unambiguous camera person
alone (there is no PIR). Missing confidence is unknown and never passes.
"""

from __future__ import annotations

from typing import Literal

from ..models import SensorSnapshot, Settings, SourceObservation

Occupancy = Literal["EMPTY", "USER_PRESENT", "TEMPORARILY_AWAY"]


def fuse_presence(sensors: SensorSnapshot, vision: SourceObservation | None, settings: Settings) -> bool:
    """Chair occupancy wins when known; otherwise one confident, unambiguous camera person."""
    if sensors["occupied"] is not None:
        return sensors["occupied"] == 1
    # Stale vision is already cleared from the snapshot, and a frame with several
    # people cannot tell whose desk it is.
    if vision and vision.diagnostics.get("ambiguous_people"):
        return False
    return (
        sensors["vision_available"] is True
        and sensors["person_detected"] is True
        and (sensors["confidence"] or 0) >= settings.confidence_min
    )


class PresenceTracker:
    """Whether someone is at the desk, the occupancy label and since when it is empty."""

    def __init__(self) -> None:
        self.present = False
        self.occupancy: Occupancy = "EMPTY"
        self.absent_since: float | None = None

    def update(self, now: float, present: bool, *, has_session: bool) -> None:
        """Record one fused presence result; an absence keeps its first moment."""
        self.present = present
        if present:
            self.occupancy = "USER_PRESENT"
            self.absent_since = None
        else:
            self.absent_since = now if self.absent_since is None else self.absent_since
            self.occupancy = "TEMPORARILY_AWAY" if has_session else "EMPTY"

    def absent_for(self, now: float) -> float:
        """Seconds since the desk became empty, or 0.0 while someone is present."""
        return 0.0 if self.absent_since is None else now - self.absent_since

    def session_closed(self) -> None:
        """The session ended while absent: nobody is temporarily away any more."""
        self.occupancy = "EMPTY"

    def reset(self) -> None:
        """Forget presence on a mode or vision change; the next step re-fuses it."""
        self.present = False
        self.occupancy = "EMPTY"
        self.absent_since = None
