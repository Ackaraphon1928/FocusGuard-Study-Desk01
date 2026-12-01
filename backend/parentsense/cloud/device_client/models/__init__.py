"""Contains all the data models used in inputs/outputs"""

from .activity_label import ActivityLabel
from .assignment_brief import AssignmentBrief
from .check_trigger import CheckTrigger
from .create_evidence_request import CreateEvidenceRequest
from .create_evidence_response import CreateEvidenceResponse
from .create_handin_request import CreateHandinRequest
from .create_handin_response import CreateHandinResponse
from .dispute_evidence_request import DisputeEvidenceRequest
from .evidence_kind import EvidenceKind
from .handin_file import HandinFile
from .handin_method import HandinMethod
from .handin_upload import HandinUpload
from .http_validation_error import HTTPValidationError
from .submit_handin_response import SubmitHandinResponse
from .tier_2_context import Tier2Context
from .validation_error import ValidationError
from .validation_error_context import ValidationErrorContext
from .vision_check_request import VisionCheckRequest
from .vision_check_response import VisionCheckResponse
from .vision_context import VisionContext
from .vision_context_occupied_type_0 import VisionContextOccupiedType0
from .vision_context_posture_type_0 import VisionContextPostureType0

__all__ = (
    "ActivityLabel",
    "AssignmentBrief",
    "CheckTrigger",
    "CreateEvidenceRequest",
    "CreateEvidenceResponse",
    "CreateHandinRequest",
    "CreateHandinResponse",
    "DisputeEvidenceRequest",
    "EvidenceKind",
    "HTTPValidationError",
    "HandinFile",
    "HandinMethod",
    "HandinUpload",
    "SubmitHandinResponse",
    "Tier2Context",
    "ValidationError",
    "ValidationErrorContext",
    "VisionCheckRequest",
    "VisionCheckResponse",
    "VisionContext",
    "VisionContextOccupiedType0",
    "VisionContextPostureType0",
)
