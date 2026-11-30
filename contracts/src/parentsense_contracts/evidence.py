"""Evidence photo metadata (spec v3 section 6.7)."""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class EvidenceKind(StrEnum):
    off_task = "off_task"
    posture = "posture"


class EvidencePhoto(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    evidence_id: str
    assignment_id: str
    attempt: int = Field(ge=1)
    kind: EvidenceKind
    label: str = Field(min_length=1)
    at: AwareDatetime
    disputed: bool = False
    dispute_note: str | None = Field(default=None, max_length=140)

    @model_validator(mode="after")
    def _check_dispute(self) -> Self:
        if self.dispute_note is not None and not self.disputed:
            raise ValueError("dispute_note needs disputed")
        return self
