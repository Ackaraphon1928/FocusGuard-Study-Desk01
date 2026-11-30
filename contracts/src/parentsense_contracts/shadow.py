"""Named Shadow documents (spec v3 section 9.3)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from parentsense_contracts.assignment import (
    AssignmentKind,
    AssignmentState,
    HandinMethod,
    WorkType,
    _check_schedule_and_handin,  # pyright: ignore[reportPrivateUsage]
)
from parentsense_contracts.family import EvidencePhotoRules, FamilyRules

MAX_SHADOW_ITEMS = 20
MAX_SHADOW_BYTES = 7000  # margin under the 8 KB Shadow limit


class PairingReport(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    code_hash: str
    expires_at: AwareDatetime


class ReportedPairing(PairingReport):
    """``PairingReport`` for the reported side: ignores fields a newer device adds."""

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    @classmethod
    def from_report(cls, report: PairingReport) -> Self:
        return cls.model_validate(report.model_dump())


class ReportedEvidencePhotoRules(EvidencePhotoRules):
    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")


class ReportedFamilyRules(FamilyRules):
    """``FamilyRules`` for the reported side: ignores rules a newer device adds."""

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    evidence_photos: ReportedEvidencePhotoRules = (  # pyright: ignore[reportIncompatibleVariableOverride]
        ReportedEvidencePhotoRules()
    )

    @classmethod
    def from_rules(cls, rules: FamilyRules) -> Self:
        return cls.model_validate(rules.model_dump())


# JSON input must stay in JSON mode (strict mode only accepts ISO strings there), which a
# before/wrap function validator would break. So accept the base models through a union
# branch instead; type checkers see only the reported variant (use ``from_rules`` /
# ``from_report`` in typed code).
if TYPE_CHECKING:
    ReportedFamily = ReportedFamilyRules
    ReportedPairingField = ReportedPairing
else:
    ReportedFamily = ReportedFamilyRules | Annotated[
        FamilyRules, AfterValidator(ReportedFamilyRules.from_rules)
    ]
    ReportedPairingField = ReportedPairing | Annotated[
        PairingReport, AfterValidator(ReportedPairing.from_report)
    ]


# AWS IoT Shadows delete null attributes (and may drop empty containers), so a stored
# ``desired`` document never contains them: every nullable field there defaults to None.
class SettingsDesired(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    config_version: int = Field(ge=0)
    household_id: str | None = None
    student_id: str | None = None
    family: FamilyRules | None = None
    comfort_proposal: dict[str, object] | None = None


class SettingsReported(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    config_version: int = Field(ge=0)
    family: ReportedFamily | None = None
    comfort_proposal: dict[str, object] | None = None
    self_sharing: dict[str, bool] = Field(default_factory=dict[str, bool])
    sharing_paused: bool = False
    pairing: ReportedPairingField | None = None
    paired: bool = False


class AssignmentItem(BaseModel):
    """The compact item carried in the ``assignments`` Shadow."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    id: str
    kind: AssignmentKind
    title: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=1, max_length=40)
    work_type: WorkType
    start_after: AwareDatetime
    due_by: AwareDatetime
    expected_minutes: int = Field(ge=5, le=240)
    handin_methods: tuple[HandinMethod, ...] = ()
    handin_default: HandinMethod | None = None
    allow_late: bool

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


class Decision(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    action: Literal["ACCEPT", "REDO"]
    due_by: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=140)

    @model_validator(mode="after")
    def _check_due_by(self) -> Self:
        if self.action == "REDO" and self.due_by is None:
            raise ValueError("REDO needs due_by")
        if self.action == "ACCEPT" and self.due_by is not None:
            raise ValueError("ACCEPT has no due_by")
        return self


class AssignmentsDesired(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    version: int = Field(ge=0)
    items: tuple[AssignmentItem, ...]
    decisions: dict[str, Decision] = Field(default_factory=dict[str, Decision])
    cancelled: tuple[str, ...] = ()


class AssignmentsReported(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="ignore")

    version: int = Field(ge=0)
    states: dict[str, AssignmentState] = Field(default_factory=dict[str, AssignmentState])
    seen: dict[str, AwareDatetime] = Field(default_factory=dict[str, AwareDatetime])


def assignments_shadow_fits(doc: AssignmentsDesired) -> bool:
    """True when ``doc`` has at most 20 items and encodes to at most 7 000 bytes."""
    return (
        len(doc.items) <= MAX_SHADOW_ITEMS
        and len(doc.model_dump_json().encode()) <= MAX_SHADOW_BYTES
    )
