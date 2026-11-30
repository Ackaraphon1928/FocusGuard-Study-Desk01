"""Response and request models of the local ParentSense API (spec v3 section 9)."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from parentsense_contracts.assignment import Assignment
from parentsense_contracts.family import FamilyRules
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
