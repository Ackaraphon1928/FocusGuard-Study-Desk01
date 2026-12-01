"""Response and request models of the local ParentSense API (spec v3 section 9)."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from parentsense_contracts.activity import CheckTrigger, Verdict
from parentsense_contracts.assignment import Assignment, HandinMethod
from parentsense_contracts.evidence import EvidencePhoto
from parentsense_contracts.family import FamilyRules
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.shadow import Decision
from parentsense_contracts.ledger import LedgerCategory, LedgerRun, LedgerTotals, UnverifiedReason


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class ErrorDetail(BaseModel):
    """FastAPI's error body, declared so the generated client can type it."""

    model_config = ConfigDict(frozen=True)

    detail: str


class LiveStatus(_View):
    category: LedgerCategory
    reason: UnverifiedReason | None
    since: AwareDatetime
    elapsed_seconds: int
    # Study block: expected_minutes * 60 - elapsed. Homework: seconds until due_by.
    remaining_seconds: int | None
    gate_reason: str | None = None


class AssignmentView(Assignment):
    ledger: LedgerTotals | None
    current: LiveStatus | None


class LedgerView(_View):
    assignment_id: str
    attempt: int
    totals: LedgerTotals
    runs: list[LedgerRun]
    provisional_seconds: int


class FamilyRulesView(_View):
    rules: FamilyRules | None
    locked: bool
    paired: bool


class GuardianView(_View):
    rules: FamilyRules | None
    active: AssignmentView | None
    sharing_paused: bool
    # Human-readable lines of what the guardian sees (spec 9.1 "Sent when").
    shares: list[str]


class PairingView(_View):
    paired: bool
    pin_set: bool
    code: str | None
    expires_at: AwareDatetime | None
    household_name: str | None
    student_name: str | None


class PinRequest(BaseModel):
    """A request body, so deliberately not strict: JSON carries no native 6-digit type."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pin: str = Field(pattern=r"^\d{6}$")


class AdminSession(_View):
    expires_at: AwareDatetime


class BeginHandinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: HandinMethod


class SubmitHandinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = None
    link: str | None = None


class DisputeEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(max_length=140)


class HandinView(_View):
    handin_id: str
    assignment_id: str
    method: HandinMethod
    pages: int
    status: Literal["capturing", "queued", "uploading", "checking", "failed", "done"]
    error: str | None
    verdict: HandinVerdict | None
    decision: Decision | None = None


class EvidenceView(EvidencePhoto):
    uploaded: bool
    # Seconds the student can still see the "photo saved" notice, by the desk's clock (0 once it has gone).
    notice_seconds_left: int = Field(default=0, ge=0)


class NudgeView(_View):
    message: str
    at: AwareDatetime


class CheckStatus(_View):
    """The activity check in flight, and the last verdict (spec v3 section 5; Console D12-D14)."""

    check_id: str | None
    state: Literal["idle", "checking", "sent_to_cloud"]
    trigger: CheckTrigger | None
    opened_at: AwareDatetime | None
    # True for a guardian's Peek (a `cmd`), so the Console says so.
    by_guardian: bool
    last: Verdict | None
    # False when the family rule keeps desk images off: no check opens.
    ai_images: bool
    # Checks left in today's cloud budget; None when the desk does not know.
    budget_left_today: int | None
