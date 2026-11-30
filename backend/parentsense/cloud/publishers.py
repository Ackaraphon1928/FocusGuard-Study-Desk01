"""Build allowlisted ParentSense telemetry and hand it to the outbox worker."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from queue import Empty, SimpleQueue
from typing import Literal, TypedDict
from uuid import uuid4

from parentsense_contracts.activity import Verdict
from parentsense_contracts.mqtt import (
    ActivityMessage,
    AssignmentMessage,
    ChairMessage,
    DeviceTopic,
    Envelope,
    EnvironmentMessage,
    HealthMessage,
    PostureMessage,
    SessionMessage,
    Source,
    device_topic,
)

from ...config import posture_model_name
from ...models import RuntimeState, SessionSummary
from ..inputs import ledger_input_from_state
from ..types import Transition
from .outbox import Outbox, Qos
from .sharing import SharingFilter


@dataclass(frozen=True)
class PublishContext:
    assignment_id: str | None
    attempt: int | None
    in_assignment: bool
    paused: bool
    clock_synced: bool
    self_sharing: Mapping[str, bool]
    sharing_paused: bool
    source: Source | None = None


class _Metadata(TypedDict):
    event_id: str
    thing_id: str
    ts: datetime
    source: Source
    clock_synced: bool
    assignment_id: str | None
    attempt: int | None


@dataclass(frozen=True)
class _TransitionPublication:
    transition: Transition
    source: Source
    ordinal: int | None


_Publication = tuple[DeviceTopic, Envelope, Qos] | _TransitionPublication


class Publishers:
    def __init__(self, outbox: Outbox, sharing: SharingFilter, thing_id: str, source: Source) -> None:
        self._outbox = outbox
        self._sharing = sharing
        self._thing_id = thing_id
        self._source: Source = source
        self._model = posture_model_name()
        self._queue: SimpleQueue[_Publication] = SimpleQueue()
        self._pending: _Publication | None = None
        self._last: dict[DeviceTopic, datetime] = {}
        self._last_posture: str | None = None
        self._last_seat: Literal[0, 1] | None = None
        self._window: tuple[str | None, int | None, Source | None] | None = None

    def _metadata(
        self, at: datetime, clock_synced: bool, assignment_id: str | None, attempt: int | None,
        source: Source | None,
    ) -> _Metadata:
        return {
            "event_id": str(uuid4()), "thing_id": self._thing_id, "ts": at,
            "source": source if source is not None else self._source, "clock_synced": clock_synced,
            "assignment_id": assignment_id, "attempt": attempt,
        }

    def _context_metadata(self, at: datetime, ctx: PublishContext) -> _Metadata:
        return self._metadata(at, ctx.clock_synced, ctx.assignment_id, ctx.attempt, ctx.source)

    def _allow(self, topic: DeviceTopic, ctx: PublishContext) -> bool:
        return self._sharing.allow(
            topic, in_assignment=ctx.in_assignment, self_sharing=ctx.self_sharing,
            sharing_paused=ctx.sharing_paused or ctx.paused,
        )

    def _due(self, topic: DeviceTopic, now: datetime, seconds: int) -> bool:
        last = self._last.get(topic)
        return last is None or now < last or (now - last).total_seconds() >= seconds

    def _emit(self, topic: DeviceTopic, message: Envelope, qos: Qos = 0) -> None:
        self._queue.put((topic, message, qos))

    def on_tick(self, now: datetime, state: RuntimeState, ctx: PublishContext) -> None:
        chair = state.get("chair", {})
        status = chair.get("status")
        if self._due("health", now, 60):
            link = status if status in ("connected", "disabled") else "not_reporting"
            self._emit("health", HealthMessage(
                **self._context_metadata(now, ctx), online=True, versions={"parentsense_schema": "1"},
                pi_temperature_c=None, outbox_depth=0, locked=ctx.assignment_id is not None,
                chair_link=link,
            ))
            self._last["health"] = now

        window = (ctx.assignment_id, ctx.attempt, ctx.source) if self._allow("chair", ctx) else None
        if window != self._window:
            self._window = window
            self._last.pop("environment", None)
            self._last.pop("posture", None)
            self._last_posture = self._last_seat = None
        if window is None:
            return
        inp = ledger_input_from_state(state)
        sensors = state["sensors"]
        if self._allow("environment", ctx) and self._due("environment", now, 10 if inp.present else 60):
            self._emit("environment", EnvironmentMessage(
                **self._context_metadata(now, ctx), temperature_c=sensors["temperature_c"],
                humidity_percent=sensors["humidity_percent"], noise_dbfs=sensors["noise_dbfs"],
            ))
            self._last["environment"] = now
        posture = sensors["posture"]
        if self._allow("posture", ctx) and (
            posture != self._last_posture or (inp.present and self._due("posture", now, 5))
        ):
            tracker = state.get("vision_runtime", {}).get("trackerState")
            self._emit("posture", PostureMessage(
                **self._context_metadata(now, ctx), label=posture, confidence=sensors["confidence"],
                model="simulator" if state["vision_source"] == "simulated" else self._model,
                tracker_state=tracker if isinstance(tracker, str) else None, fps=sensors["fps"],
            ))
            self._last["posture"] = now
            self._last_posture = posture
        seat: Literal[0, 1] | None = None if inp.chair_occupied is None else (1 if inp.chair_occupied else 0)
        if seat != self._last_seat:
            self._emit_chair(now, ctx, seat, chair.get("imu_available") if status == "connected" else None)
            self._last_seat = seat

    def _emit_chair(
        self, at: datetime, ctx: PublishContext, seat: Literal[0, 1] | None, imu: object,
        *, duration_ms: int | None = None, gyro_rms: float | None = None, accel_dyn: float | None = None,
    ) -> None:
        self._emit("chair", ChairMessage(
            **self._context_metadata(at, ctx), occupied=seat, imu_ok=imu if isinstance(imu, bool) else None,
            episode_duration_ms=duration_ms, gyro_rms_deg_s=gyro_rms, accel_dyn_g=accel_dyn,
        ))

    def on_motion_episode(
        self, now: datetime, ctx: PublishContext, *, duration_ms: int,
        gyro_rms: float | None, accel_dyn: float | None, imu_ok: bool | None,
    ) -> None:
        if self._allow("chair", ctx):
            self._emit_chair(now, ctx, 1, imu_ok, duration_ms=duration_ms, gyro_rms=gyro_rms, accel_dyn=accel_dyn)

    def on_transition(self, t: Transition, *, source: Source | None = None, ordinal: int | None = None) -> None:
        self._queue.put(_TransitionPublication(t, source if source is not None else self._source, ordinal))

    def on_verdict(self, v: Verdict, ctx: PublishContext) -> None:
        if self._allow("activity", ctx):
            self._emit("activity", ActivityMessage(**self._context_metadata(v.captured_at, ctx), verdict=v), 1)

    def on_session(self, now: datetime, summary: SessionSummary, ctx: PublishContext) -> None:
        if self._allow("session", ctx) and summary["reportable"]:
            self._emit("session", SessionMessage(
                **self._context_metadata(now, ctx), summary=dict(summary),
            ), 1)

    def flush(self, transition_clock: Callable[[Transition], bool] | None = None) -> None:
        """Run on the worker. Retain the head until its SQLite transaction succeeds."""
        while True:
            if self._pending is None:
                try:
                    self._pending = self._queue.get_nowait()
                except Empty:
                    return
            publication = self._pending
            if isinstance(publication, _TransitionPublication):
                t = publication.transition
                summary = t.summary
                synced = not summary.clock_unsynced if summary else (
                    transition_clock(t) if transition_clock else False
                )
                message = AssignmentMessage(
                    **self._metadata(t.at, synced, t.assignment_id, t.attempt, publication.source),
                    at=t.at, state=t.to_state, summary=summary,
                    totals=summary.totals if summary else None, handin_id=summary.handin_id if summary else None,
                )
                topic = device_topic(self._thing_id, "assignment")
                if publication.ordinal is None:
                    self._outbox.enqueue(topic, message, qos=1)
                else:
                    self._outbox.enqueue_transition(topic, message, publication.ordinal)
            else:
                topic, message, qos = publication
                if isinstance(message, HealthMessage):
                    message = message.model_copy(update={"outbox_depth": self._outbox.depth()})
                self._outbox.enqueue(device_topic(self._thing_id, topic), message, qos=qos)
            self._pending = None
