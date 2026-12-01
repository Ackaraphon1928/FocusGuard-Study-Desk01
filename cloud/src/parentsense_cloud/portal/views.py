from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from parentsense_contracts.activity import ActivityLabel, Verdict
from parentsense_contracts.assignment import Assignment, AssignmentKind, AssignmentState, HandinMethod, WorkType
from parentsense_contracts.cmd import AckStatus, CommandKind
from parentsense_contracts.evidence import EvidencePhoto
from parentsense_contracts.family import AgeProfile, FamilyRules, ReportPersona, SpotChecks
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.ledger import LedgerTotals, WindowSummary
from parentsense_contracts.mqtt import ChairMessage, EnvironmentMessage, HealthMessage, PostureMessage

Grade = Literal["P1", "P2", "P3", "P4", "P5", "P6", "M1", "M2", "M3"]


class DeviceRef(BaseModel):
    thing_id: str
    student_id: str


class Household(BaseModel):
    household_id: str
    name: str
    timezone: str
    role: Literal["guardian"] = "guardian"
    devices: list[DeviceRef] = Field(default_factory=list[DeviceRef])


class Me(BaseModel):
    user_id: str
    households: list[Household]


class Student(BaseModel):
    student_id: str
    household_id: str
    display_name: str
    grade: Grade
    age_profile: AgeProfile


class LiveSnapshot(BaseModel):
    environment: EnvironmentMessage | None = None
    posture: PostureMessage | None = None
    chair: ChairMessage | None = None


class AssignmentSummary(BaseModel):
    assignment_id: str
    title: str
    kind: AssignmentKind
    state: AssignmentState
    attempt: int
    started_at: AwareDatetime | None
    totals: LedgerTotals | None
    current_label: ActivityLabel | None
    provisional: bool


class DeviceStatus(BaseModel):
    online: bool
    last_seen: AwareDatetime | None
    health: HealthMessage | None
    current: AssignmentSummary | None
    live: LiveSnapshot


class AssignmentListItem(Assignment):
    sync: Literal["waiting_for_desk", "synced"]


class TimelineItem(BaseModel):
    ts: AwareDatetime
    kind: Literal["verdict", "transition", "episode", "evidence"]
    verdict: Verdict | None = None
    state: AssignmentState | None = None
    evidence_id: str | None = None
    text: str


class EvidencePhotoView(EvidencePhoto):
    url: str | None


class Narrative(BaseModel):
    persona: ReportPersona
    text: str
    source: Literal["model", "template"]
    cousin_line: str | None
    footnote: str | None
    generated_at: AwareDatetime


class Report(BaseModel):
    assignment: Assignment
    windows: list[WindowSummary]
    timeline: list[TimelineItem]
    handin: HandinVerdict | None
    narrative: Narrative | None
    evidence: list[EvidencePhotoView]


class SettingsView(BaseModel):
    rules: FamilyRules
    custom: bool
    sync: Literal["waiting_for_desk", "applied"]


class CommandView(BaseModel):
    cmd_id: str
    kind: CommandKind
    status: AckStatus | Literal["sent", "device_offline"]
    issued_at: AwareDatetime
    check_id: str | None
    verdict: Verdict | None


class HandinDownload(BaseModel):
    name: str
    url: str


class HandinView(BaseModel):
    handin_id: str
    verdict: HandinVerdict | None
    files: list[HandinDownload]


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateHouseholdRequest(RequestBody):
    name: str = Field(min_length=1)
    timezone: str = "Asia/Bangkok"


class CreateStudentRequest(RequestBody):
    display_name: str = Field(min_length=1)
    grade: Grade


class PairDeviceRequest(RequestBody):
    code: str = Field(min_length=1, max_length=64)
    student_id: str


class CreateAssignmentRequest(RequestBody):
    thing_id: str
    kind: AssignmentKind
    title: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=1, max_length=40)
    work_type: WorkType
    start_after: AwareDatetime
    due_by: AwareDatetime
    expected_minutes: int = Field(ge=5, le=240)
    handin_methods: tuple[HandinMethod, ...]
    handin_default: HandinMethod | None = None
    allow_late: bool
    repeat: None = None
    description: str | None = Field(default=None, max_length=500)


class UpdateAssignmentRequest(RequestBody):
    title: str | None = Field(default=None, min_length=1, max_length=80)
    subject: str | None = Field(default=None, min_length=1, max_length=40)
    start_after: AwareDatetime | None = None
    due_by: AwareDatetime | None = None
    expected_minutes: int | None = Field(default=None, ge=5, le=240)
    handin_methods: tuple[HandinMethod, ...] | None = None
    handin_default: HandinMethod | None = None
    allow_late: bool | None = None
    # Send null to clear it.
    description: str | None = Field(default=None, max_length=500)


class HandinDecisionRequest(RequestBody):
    action: Literal["ACCEPT", "REDO"]
    due_by: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=140)


class EvidencePhotoUpdate(RequestBody):
    off_task: bool | None = None
    posture: bool | None = None


class UpdateSettingsRequest(RequestBody):
    enforcement_buzzer: bool | None = None
    spot_checks: SpotChecks | None = None
    ai_images: bool | None = None
    evidence_photos: EvidencePhotoUpdate | None = None
    age_profile: AgeProfile | None = None
    report_persona: ReportPersona | None = None
    cousin_name: str | None = Field(default=None, min_length=1, max_length=30)


class SendCommandRequest(RequestBody):
    kind: CommandKind
    message: str | None = Field(default=None, min_length=1, max_length=80)
