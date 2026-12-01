from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from parentsense_contracts.activity import ActivityLabel, CheckTrigger
from parentsense_contracts.assignment import HandinMethod
from parentsense_contracts.evidence import EvidenceKind
from parentsense_contracts.mqtt import PostureLabel


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Tier2Context(RequestBody):
    top: str
    score: float = Field(ge=0, le=1)


class VisionContext(RequestBody):
    posture: PostureLabel | None = None
    occupied: Literal[0, 1] | None = None
    accel_dyn_g: float | None = None
    noise_dbfs: float | None = None
    temperature_c: float | None = None
    tier2: Tier2Context | None = None


class VisionCheckRequest(RequestBody):
    image_jpeg_b64: str
    check_id: str
    trigger: CheckTrigger
    assignment_id: str
    context: VisionContext


class VisionCheckResponse(BaseModel):
    activity: ActivityLabel
    confidence: float = Field(ge=0, le=1)
    material: str | None
    evidence: str | None
    model: str
    latency_ms: int = Field(ge=0)


class HandinFile(RequestBody):
    name: str
    content_type: str
    bytes: int = Field(ge=1)


class CreateHandinRequest(RequestBody):
    assignment_id: str
    method: HandinMethod
    files: list[HandinFile]
    note: str | None = None
    link: str | None = None


class HandinUpload(BaseModel):
    name: str
    put_url: str
    max_bytes: int


class CreateHandinResponse(BaseModel):
    handin_id: str
    uploads: list[HandinUpload]


class AssignmentBrief(BaseModel):
    assignment_id: str
    description: str | None


class SubmitHandinResponse(BaseModel):
    status: Literal["CHECKING"]


class CreateEvidenceRequest(RequestBody):
    evidence_id: str
    assignment_id: str
    kind: EvidenceKind
    label: str = Field(min_length=1)
    at: AwareDatetime
    bytes: int = Field(ge=1)


class CreateEvidenceResponse(BaseModel):
    put_url: str
    max_bytes: int


class DisputeEvidenceRequest(RequestBody):
    note: str = Field(max_length=140)
