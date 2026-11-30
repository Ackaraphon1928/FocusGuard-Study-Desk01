"""Cloud-to-edge commands and acknowledgements (spec v3 sections 7.4 and 9.1)."""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class CommandKind(StrEnum):
    nudge = "nudge"
    capture_now = "capture_now"
    calibrate_posture = "calibrate_posture"


class AckStatus(StrEnum):
    done = "done"
    expired = "expired"
    not_in_assignment = "not_in_assignment"
    rate_limited = "rate_limited"
    rejected = "rejected"


class Command(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    cmd_id: str
    kind: CommandKind
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    message: str | None = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be after issued_at")
        if self.kind is CommandKind.nudge:
            if self.message is None:
                raise ValueError("a nudge needs a message")
        elif self.message is not None:
            raise ValueError("only a nudge has a message")
        return self


class CommandAck(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    cmd_id: str
    status: AckStatus
    at: AwareDatetime
    check_id: str | None
