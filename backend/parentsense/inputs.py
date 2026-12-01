"""What the evidence ledger reads each second, and how it is derived from the engine state."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, cast

from ..models import RuntimeState

__all__ = ["DARK_LUMA", "LedgerInput", "camera_dark", "ledger_input_from_state"]

DARK_LUMA: Final = 20.0  # mean brightness (0 to 255) below which the camera sees nothing useful


@dataclass(frozen=True)
class LedgerInput:
    """One second of sensor facts for ``EvidenceLedger.add_second``.

    ``chair_occupied`` and ``vision_available`` are tri-state facts reduced to what the ledger
    needs: ``None`` means the chair has no usable reading; ``vision_available`` is False when the
    camera reading is missing or stale, never "assumed fine". ``seat_vacant`` is the engine's
    occupancy reading being exactly ``0`` (held while the chair link reconnects, unlike
    ``chair_occupied``); with ``person_seen`` it means the chair and the camera disagree.
    """

    present: bool
    posture: str
    camera_moving: bool
    camera_dark: bool
    person_seen: bool
    chair_occupied: bool | None
    vision_available: bool
    on_break: bool
    seat_vacant: bool = False

def _section(state: RuntimeState, key: str) -> Mapping[str, object]:
    value = cast("Mapping[str, object]", state).get(key)
    return cast("Mapping[str, object]", value) if isinstance(value, Mapping) else {}


def _chair_occupied(state: RuntimeState, occupied: object) -> bool | None:
    """The chair's own occupancy, or ``None`` when it has no usable reading.

    Taken from the chair snapshot's ``last_fact`` only while the chair link is ``connected``,
    and only while the engine still holds a chair occupancy reading (``sensors.occupied`` is
    not ``None``; the engine drops the chair source once its fact is stale). Anything else is
    ``None``, never ``False``: a silent or offline chair does not prove the seat is empty.
    """
    chair = _section(state, "chair")
    if chair.get("status") != "connected" or occupied is None:
        return None
    fact = chair.get("last_fact")
    if not isinstance(fact, Mapping):
        return None
    seat = cast("Mapping[str, object]", fact).get("occupied")
    return seat if isinstance(seat, bool) else None


def camera_dark(luma: float | None, chair_occupied: bool | None) -> bool:
    """A dark frame while the chair says someone sits there: the camera is covered or the room is dark.

    Brightness is only a reason when the chair is occupied (an empty dark room is just a room), and
    "no frame" (``None``) is never dark.
    """
    return chair_occupied is True and luma is not None and luma < DARK_LUMA


def ledger_input_from_state(state: RuntimeState, *, camera_dark: bool = False) -> LedgerInput:
    """Reduce an engine ``RuntimeState`` to the ledger's per-second input.

    ``present`` is ``sensors.occupied == 1``, or, when occupancy is unknown, a detected person.
    ``camera_dark`` is supplied by the caller (see ``camera_dark``).
    """
    sensors = _section(state, "sensors")
    occupied = sensors.get("occupied")
    person_detected = sensors.get("person_detected")
    session = cast("Mapping[str, object] | None", cast("Mapping[str, object]", state).get("session"))
    posture = sensors.get("posture")
    return LedgerInput(
        present=occupied == 1 or (occupied is None and person_detected is True),
        posture=posture if isinstance(posture, str) else "UNKNOWN",
        camera_moving=_section(state, "vision_runtime").get("cameraMoving") is True,
        camera_dark=camera_dark,
        person_seen=person_detected is True,
        chair_occupied=_chair_occupied(state, occupied),
        vision_available=sensors.get("vision_available") is True,
        on_break=session is not None and session.get("state") == "BREAK",
        seat_vacant=occupied == 0,
    )
