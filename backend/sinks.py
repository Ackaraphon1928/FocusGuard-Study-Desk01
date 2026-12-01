"""Event sinks: consumers of events the engine has already stored.

The engine calls each sink synchronously under its lock, so every sink must
return quickly and must never block on I/O.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from .models import EventRecord

if TYPE_CHECKING:
    from .hardware.interfaces import Buzzer
    from .integrations import MqttBridge

# Pi alert patterns (count, on seconds, off seconds): ``warning`` is the pi_hub pair of short beeps.
PATTERNS: dict[str, tuple[int, float, float]] = {
    "warning": (2, 0.12, 0.08),
    "gentle": (1, 0.3, 0.0),
    "nudge": (1, 0.08, 0.0),
    "enforcement": (3, 0.15, 0.10),
}


class EventSink(Protocol):
    def handle(self, event: EventRecord) -> None: ...


class MqttEventSink:
    """Publishes hardware-mode events; demo events never leave the process."""

    def __init__(self, bridge: MqttBridge) -> None:
        self.bridge = bridge

    def handle(self, event: EventRecord) -> None:
        if event["mode"] == "hardware":
            self.bridge.publish_event(event)


class BuzzerSink:
    """Beeps the real buzzer for hardware-mode events the engine flagged with ``beep``.

    The event's ``beep_pattern`` picks the pattern (none means ``warning``). ``enforcement`` is the
    guardian's own alerts ignore the student's ``buzzer_enabled``; other patterns respect it
    (``enabled``). ``gentle`` replaces ``warning`` for an elementary-age desk (``gentle``).
    """

    def __init__(self, buzzer: Buzzer, *, enabled: Callable[[], bool] = lambda: True,
                 gentle: Callable[[], bool] = lambda: False) -> None:
        self.buzzer = buzzer
        self.enabled = enabled
        self.gentle = gentle

    def handle(self, event: EventRecord) -> None:
        if event.get("beep") is not True or event["mode"] != "hardware":
            return
        pattern = event.get("beep_pattern", "warning")
        if pattern not in {"enforcement", "nudge"} and not self.enabled():
            return
        if pattern == "warning" and self.gentle():
            pattern = "gentle"
        count, on_s, off_s = PATTERNS[pattern]
        self.buzzer.beep(count=count, on_s=on_s, off_s=off_s)
