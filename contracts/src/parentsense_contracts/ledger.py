"""Evidence ledger models (spec v3 section 6.3)."""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from parentsense_contracts.assignment import AssignmentState


class LedgerCategory(StrEnum):
    on_task = "on_task"
    screen = "screen"
    off_task = "off_task"
    break_ = "break"
    unverified = "unverified"
    paused = "paused"
    offline = "offline"


class UnverifiedReason(StrEnum):
    no_check = "no_check"
    unclear = "unclear"
    budget_exhausted = "budget_exhausted"
    ai_unavailable = "ai_unavailable"
    camera_dark = "camera_dark"
    no_person_seen = "no_person_seen"
    camera_moving = "camera_moving"
    chair_unavailable = "chair_unavailable"
    model_unknown = "model_unknown"
    sensors_stale = "sensors_stale"
    lock_violation = "lock_violation"


class LedgerRun(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    category: LedgerCategory
    reason: UnverifiedReason | None
    start: AwareDatetime
    seconds: int = Field(ge=1)

    @model_validator(mode="after")
    def _check_reason(self) -> Self:
        unverified = self.category is LedgerCategory.unverified
        if unverified and self.reason is None:
            raise ValueError("an unverified run needs a reason")
        if not unverified and self.reason is not None:
            raise ValueError("only an unverified run has a reason")
        return self


class LedgerTotals(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    seconds: dict[LedgerCategory, int]
    unverified_by_reason: dict[UnverifiedReason, int]

    @property
    def present_seconds(self) -> int:
        s = self.seconds
        return (
            s[LedgerCategory.on_task]
            + s[LedgerCategory.screen]
            + s[LedgerCategory.off_task]
            + s[LedgerCategory.unverified]
        )

    @model_validator(mode="after")
    def _check_totals(self) -> Self:
        missing = set(LedgerCategory) - set(self.seconds)
        if missing:
            raise ValueError(f"missing ledger categories: {sorted(missing)}")
        if any(v < 0 for v in self.seconds.values()):
            raise ValueError("ledger seconds must be >= 0")
        if any(v < 0 for v in self.unverified_by_reason.values()):
            raise ValueError("unverified_by_reason seconds must be >= 0")
        return self


class ConditionsSummary(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    temperature_c_avg: float | None
    humidity_percent_avg: float | None
    noise_dbfs_avg: float | None
    posture_good_ratio: float | None = Field(ge=0, le=1)
    motion_episodes: int | None = Field(ge=0)
    posture_warnings: int = Field(ge=0)


class WindowSummary(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    assignment_id: str
    attempt: int = Field(ge=1)
    started_at: AwareDatetime
    ended_at: AwareDatetime
    end_state: AssignmentState
    totals: LedgerTotals
    phone_parked_seconds: int = Field(ge=0)
    conditions: ConditionsSummary
    handin_id: str | None
    clock_unsynced: bool
    lock_violations: int = Field(ge=0)

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if self.ended_at < self.started_at:
            raise ValueError("ended_at must not be before started_at")
        return self
