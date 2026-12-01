"""Assignment schema and state machine (spec v3 sections 3.2 and 6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class AssignmentState(StrEnum):
    SCHEDULED = "SCHEDULED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    HANDIN_PENDING = "HANDIN_PENDING"
    SUBMITTED = "SUBMITTED"
    ACCEPTED = "ACCEPTED"
    FINISHED = "FINISHED"
    OVERDUE = "OVERDUE"
    CANCELLED = "CANCELLED"


class AssignmentKind(StrEnum):
    study_block = "study_block"
    homework = "homework"


class WorkType(StrEnum):
    paper = "paper"
    screen = "screen"
    mixed = "mixed"


class HandinMethod(StrEnum):
    photo = "photo"
    file = "file"
    mark_done = "mark_done"


_S = AssignmentState

TRANSITIONS: Mapping[AssignmentState, frozenset[AssignmentState]] = MappingProxyType(
    {
        _S.SCHEDULED: frozenset({_S.ACTIVE, _S.OVERDUE, _S.CANCELLED}),
        _S.ACTIVE: frozenset(
            {_S.PAUSED, _S.HANDIN_PENDING, _S.FINISHED, _S.OVERDUE, _S.CANCELLED}
        ),
        _S.PAUSED: frozenset(
            {_S.ACTIVE, _S.HANDIN_PENDING, _S.FINISHED, _S.OVERDUE, _S.CANCELLED}
        ),
        _S.HANDIN_PENDING: frozenset({_S.ACTIVE, _S.SUBMITTED}),
        _S.SUBMITTED: frozenset({_S.ACCEPTED, _S.SCHEDULED}),
        _S.OVERDUE: frozenset({_S.HANDIN_PENDING, _S.CANCELLED}),
        _S.ACCEPTED: frozenset(),
        _S.FINISHED: frozenset(),
        _S.CANCELLED: frozenset(),
    }
)

TERMINAL_STATES: frozenset[AssignmentState] = frozenset(
    {_S.ACCEPTED, _S.FINISHED, _S.CANCELLED}
)

LATE_WINDOW = timedelta(hours=24)


def can_transition(a: AssignmentState, b: AssignmentState) -> bool:
    return b in TRANSITIONS[a]


def _check_schedule_and_handin(
    kind: AssignmentKind,
    start_after: datetime,
    due_by: datetime,
    handin_methods: tuple[HandinMethod, ...],
    handin_default: HandinMethod | None,
) -> None:
    """Shared by ``Assignment`` and the compact Shadow ``AssignmentItem``."""
    if due_by <= start_after:
        raise ValueError("due_by must be after start_after")
    if kind is AssignmentKind.study_block:
        if handin_methods or handin_default is not None:
            raise ValueError("a study_block has no hand-in")
    else:
        if not handin_methods:
            raise ValueError("homework needs at least one hand-in method")
        if len(set(handin_methods)) != len(handin_methods):
            raise ValueError("handin_methods must not repeat")
        if handin_default is not None and handin_default not in handin_methods:
            raise ValueError("handin_default must be one of handin_methods")


class Assignment(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    assignment_id: str
    household_id: str
    thing_id: str
    student_id: str
    created_by: str
    kind: AssignmentKind
    title: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=1, max_length=40)
    work_type: WorkType
    start_after: AwareDatetime
    due_by: AwareDatetime
    expected_minutes: int = Field(ge=5, le=240)
    handin_methods: tuple[HandinMethod, ...]
    handin_default: HandinMethod | None
    allow_late: bool
    repeat: None = None
    state: AssignmentState = AssignmentState.SCHEDULED
    redo_count: int = Field(default=0, ge=0)
    seen_at: AwareDatetime | None = None
    # What the finished work should look like. Lives in the cloud row only: the compact
    # Shadow ``AssignmentItem`` has a 7 KB budget for 20 items, so desks fetch it from the
    # device API. Never an input to the activity check (it would bias the verdict).
    description: str | None = Field(default=None, max_length=500)

    @field_validator("description", mode="before")
    @classmethod
    def _blank_description_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @property
    def attempt(self) -> int:
        return self.redo_count + 1

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        _check_schedule_and_handin(
            self.kind,
            self.start_after,
            self.due_by,
            self.handin_methods,
            self.handin_default,
        )
        return self
