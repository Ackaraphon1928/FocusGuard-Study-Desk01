"""Activity labels and verdicts (spec v3 sections 5.5 and 6.4)."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from parentsense_contracts.ledger import LedgerCategory, UnverifiedReason


class ActivityLabel(StrEnum):
    WRITING = "WRITING"
    READING = "READING"
    SCREEN_WORK = "SCREEN_WORK"
    PHONE_IN_USE = "PHONE_IN_USE"
    HEAD_DOWN = "HEAD_DOWN"
    OTHER = "OTHER"
    UNCLEAR = "UNCLEAR"


class CheckTrigger(StrEnum):
    T1 = "T1"
    T2 = "T2"
    T3 = "T3"
    T4 = "T4"
    T5 = "T5"
    T6 = "T6"


_L = ActivityLabel
_C = LedgerCategory

ACTIVITY_CATEGORY: Mapping[ActivityLabel, LedgerCategory] = MappingProxyType(
    {
        _L.WRITING: _C.on_task,
        _L.READING: _C.on_task,
        _L.SCREEN_WORK: _C.screen,
        _L.PHONE_IN_USE: _C.off_task,
        _L.HEAD_DOWN: _C.off_task,
        _L.OTHER: _C.off_task,
        _L.UNCLEAR: _C.unverified,
    }
)


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    check_id: str
    label: ActivityLabel
    confidence: float = Field(ge=0, le=1)
    tier: Literal[1, 2, 3]
    trigger: CheckTrigger
    captured_at: AwareDatetime
    phone_parked: bool = False
    cmd_id: str | None = None
    reason: UnverifiedReason | None = None
    material: str | None = None
    evidence: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _check_reason(self) -> Self:
        unclear = self.label is ActivityLabel.UNCLEAR
        if unclear and self.reason is None:
            raise ValueError("an UNCLEAR verdict needs a reason")
        if not unclear and self.reason is not None:
            raise ValueError("only an UNCLEAR verdict has a reason")
        return self
