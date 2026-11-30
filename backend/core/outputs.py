"""Engine outputs: stored events, event sinks, recorded samples and the buzzer pulse.

The bus holds no lock and never reads the clock. The engine calls it under its
own lock and passes ``now``; the context callable reports the engine's current
mode and vision selection when an event is emitted.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import logging
from typing import Protocol, Unpack
import uuid

from ..events import EventType
from ..models import VISION_SOURCES, EventMetadata, EventRecord, Mode, SamplePoint, VisionInput, VisionSource, iso
from ..sinks import EventSink
from ..storage import Store

logger = logging.getLogger("focusguard.engine")

BUZZER_PULSE_SECONDS = 1.0


@dataclass(frozen=True)
class EventContext:
    """The engine's mode and vision selection at the moment an event is emitted."""

    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput


class EventEmitter(Protocol):
    def __call__(self, event_type: EventType, message: str, now: float, severity: str = "info",
                 **metadata: Unpack[EventMetadata]) -> EventRecord: ...


SampleListener = Callable[[SamplePoint], None]


def effective_vision_input(source: VisionSource, selected: VisionInput) -> VisionInput | None:
    """The camera input that actually feeds ``source``; simulated vision has none."""
    if source == "pc_camera":
        return selected
    return "python_backend" if source == "hardware_camera" else None


def _failure(exc: Exception) -> str:
    return " ".join(f"{type(exc).__name__}: {exc}".split())


def _listener_name(listener: SampleListener) -> str:
    name: object = getattr(listener, "__qualname__", None)
    return name if isinstance(name, str) else type(listener).__name__


@dataclass
class BuzzerPulse:
    """The bounded warning buzzer: one pulse keeps it on for one second."""

    until: float = 0.0

    def pulse(self, now: float) -> None:
        self.until = now + BUZZER_PULSE_SECONDS

    def on(self, now: float, *, enabled: bool, active: bool) -> bool:
        return enabled and active and now < self.until

    def reset(self) -> None:
        self.until = 0.0


class OutputBus:
    """Store each event and sample first, then fan it out to isolated consumers."""

    def __init__(self, store: Store, context: Callable[[], EventContext], sinks: Sequence[EventSink] = ()) -> None:
        self.store = store
        self._context = context
        self.sinks: list[EventSink] = list(sinks)
        self.sample_listeners: list[SampleListener] = []
        self.buzzer = BuzzerPulse()

    def add_sink(self, sink: EventSink) -> None:
        self.sinks.append(sink)

    def add_sample_listener(self, listener: SampleListener) -> None:
        self.sample_listeners.append(listener)

    def emit(self, event_type: EventType, message: str, now: float, severity: str = "info",
             **metadata: Unpack[EventMetadata]) -> EventRecord:
        context = self._context()
        vision_source = metadata.get("vision_source", context.vision_source)
        if vision_source not in VISION_SOURCES:
            raise ValueError("Invalid event vision source")
        vision_input = (metadata["vision_input"] if "vision_input" in metadata
                        else effective_vision_input(vision_source, context.vision_input))
        if vision_input not in {None, "python_backend", "pc_camera"}:
            raise ValueError("Invalid event vision input")
        data: EventRecord = {"id": uuid.uuid4().hex, "event_type": event_type, "severity": severity, "message": message,
                             "timestamp": iso(now), "mode": metadata.get("mode", context.mode),
                             "vision_source": vision_source, "vision_input": vision_input}
        if "session_id" in metadata:
            data["session_id"] = metadata["session_id"]
        if "scenario" in metadata:
            data["scenario"] = metadata["scenario"]
        if "changed" in metadata:
            data["changed"] = metadata["changed"]
        if "restorative" in metadata:
            data["restorative"] = metadata["restorative"]
        if "source" in metadata:
            data["source"] = metadata["source"]
        if "beep" in metadata:
            data["beep"] = metadata["beep"]
        if "beep_pattern" in metadata:
            data["beep_pattern"] = metadata["beep_pattern"]
        self.store.save_event(data, now)
        for sink in self.sinks:
            try:
                sink.handle(data)
            except Exception as exc:
                logger.warning("event sink failed sink=%s error=%s", type(sink).__name__, _failure(exc))
        logger.log(logging.WARNING if severity in {"warning", "critical"} else logging.INFO,
                   "event=%s mode=%s vision=%s input=%s session=%s message=%s", event_type, context.mode,
                   vision_source, vision_input or "-", metadata.get("session_id", "-"), message)
        return data

    def record_sample(self, now: float, session_id: str | None, point: SamplePoint) -> None:
        self.store.sample(now, point["mode"], session_id, point)
        for listener in self.sample_listeners:
            try:
                listener(point)
            except Exception as exc:
                logger.warning("sample listener failed listener=%s error=%s", _listener_name(listener), _failure(exc))
