"""Assignment schema and state machine (spec v3 sections 3.2 and 6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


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

    @property
    def attempt(self) -> int:
        return self.redo_count + 1

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.due_by <= self.start_after:
            raise ValueError("due_by must be after start_after")
        if self.kind is AssignmentKind.study_block:
            if self.handin_methods or self.handin_default is not None:
                raise ValueError("a study_block has no hand-in")
        else:
            if not self.handin_methods:
                raise ValueError("homework needs at least one hand-in method")
            if len(set(self.handin_methods)) != len(self.handin_methods):
                raise ValueError("handin_methods must not repeat")
            if self.handin_default is not None and self.handin_default not in self.handin_methods:
                raise ValueError("handin_default must be one of handin_methods")
        return self
