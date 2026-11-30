"""MQTT topics and payloads (spec v3 section 9.1)."""

from __future__ import annotations

import uuid
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from parentsense_contracts.activity import Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.ledger import LedgerTotals, WindowSummary

Source = Literal["hardware", "simulator"]

PostureLabel = Literal["GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT", "NO_PERSON", "UNKNOWN"]

DeviceTopic = Literal[
    "chair",
    "environment",
    "posture",
    "activity",
    "assignment",
    "session",
    "health",
    "cmd",
    "cmd/ack",
    "handin/result",
]


def device_topic(thing_id: str, name: DeviceTopic) -> str:
    return f"parentsense/v1/{thing_id}/{name}"


def live_topic(household_id: str, thing_id: str, name: str) -> str:
    """Republished topic for the live view; browsers never see device topics."""
    return f"parentsense/v1/live/{household_id}/{thing_id}/{name}"


class Envelope(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    schema_version: Literal[1] = 1
    event_id: str
    thing_id: str
    ts: AwareDatetime
    source: Source
    clock_synced: bool
    assignment_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)

    @field_validator("event_id")
    @classmethod
    def _uuid4(cls, value: str) -> str:
        parsed = uuid.UUID(value)
        if parsed.version != 4 or str(parsed) != value:
            raise ValueError("event_id must be a lower-case hyphenated UUID4")
        return value

    @model_validator(mode="after")
    def _assignment_and_attempt_together(self) -> Self:
        if (self.assignment_id is None) != (self.attempt is None):
            raise ValueError("assignment_id and attempt are either both set or both None")
        return self


class _AssignmentEnvelope(Envelope):
    """An envelope whose assignment_id and attempt must be set."""

    @model_validator(mode="after")
    def _require_assignment(self) -> Self:
        if self.assignment_id is None:
            raise ValueError("assignment_id and attempt are required")
        return self


class ChairMessage(Envelope):
    occupied: Literal[0, 1] | None
    episode_duration_ms: int | None
    gyro_rms_deg_s: float | None
    accel_dyn_g: float | None
    imu_ok: bool | None


class EnvironmentMessage(Envelope):
    temperature_c: float | None
    humidity_percent: float | None
    noise_dbfs: float | None


class PostureMessage(Envelope):
    label: PostureLabel
    confidence: float | None
    model: str
    tracker_state: str | None
    fps: float | None


class ActivityMessage(Envelope):
    verdict: Verdict


class AssignmentMessage(_AssignmentEnvelope):
    state: AssignmentState
    at: AwareDatetime
    totals: LedgerTotals | None
    summary: WindowSummary | None
    handin_id: str | None


class SessionMessage(Envelope):
    summary: dict[str, object]


class HealthMessage(Envelope):
    online: bool
    versions: dict[str, str]
    pi_temperature_c: float | None
    outbox_depth: int = Field(ge=0)
    locked: bool
    chair_link: str


class HandinResultMessage(_AssignmentEnvelope):
    """Published by the cloud on ``handin/result``."""

    verdict: HandinVerdict
