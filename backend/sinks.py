"""Event sinks: consumers of events the engine has already stored.

The engine calls each sink synchronously under its lock, so every sink must
return quickly and must never block on I/O.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from .models import EventRecord

if TYPE_CHECKING:
    from .hardware.interfaces import Buzzer
    from .integrations import MqttBridge

# Pi alert pattern: two short beeps (from pi_hub).
ALERT_COUNT = 2
ALERT_ON_S = 0.12
ALERT_OFF_S = 0.08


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
    """Beeps the real buzzer for hardware-mode warnings the engine flagged with ``beep``."""

    def __init__(self, buzzer: Buzzer) -> None:
        self.buzzer = buzzer

    def handle(self, event: EventRecord) -> None:
        if event.get("beep") is True and event["mode"] == "hardware":
            self.buzzer.beep(count=ALERT_COUNT, on_s=ALERT_ON_S, off_s=ALERT_OFF_S)
