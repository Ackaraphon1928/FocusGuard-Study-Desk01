"""Hand-in verdict (spec v3 section 6.4)."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from parentsense_contracts.assignment import HandinMethod


class Completion(StrEnum):
    EMPTY = "EMPTY"
    PARTIAL = "PARTIAL"
    MOSTLY = "MOSTLY"
    COMPLETE = "COMPLETE"
    UNCLEAR = "UNCLEAR"
    SELF_REPORTED = "SELF_REPORTED"


class HandinVerdict(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    handin_id: str
    method: HandinMethod
    matches_subject: Literal["YES", "NO", "UNCLEAR"] | None
    material: str | None
    completion: Completion
    confidence: float | None = Field(ge=0, le=1)
    evidence: str | None
    reuse_suspected: bool
    late: bool

    @model_validator(mode="after")
    def _check_method(self) -> Self:
        mark_done = self.method is HandinMethod.mark_done
        if mark_done != (self.completion is Completion.SELF_REPORTED):
            raise ValueError("completion is SELF_REPORTED if and only if method is mark_done")
        if mark_done and self.matches_subject is not None:
            raise ValueError("a mark_done hand-in has no subject match")
        return self
