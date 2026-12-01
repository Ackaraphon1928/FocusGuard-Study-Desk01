from fastapi import FastAPI, HTTPException, Response

from parentsense_cloud.device import routes_assignments, routes_evidence, routes_handin
from parentsense_cloud.device.views import (
    AssignmentBrief,
    CreateEvidenceRequest,
    CreateEvidenceResponse,
    CreateHandinRequest,
    CreateHandinResponse,
    DisputeEvidenceRequest,
    SubmitHandinResponse,
    VisionCheckRequest,
    VisionCheckResponse,
)


def create_device_app() -> FastAPI:
    app = FastAPI(title="ParentSense Device API", version="1.0.0")
    base = "/v1/devices/{thingId}"

    @app.post(
        f"{base}/vision-check", operation_id="visionCheck",
        responses={403: {"description": "Forbidden"}, 429: {"description": "Daily budget exhausted"}},
    )
    def vision_check(thingId: str, body: VisionCheckRequest) -> VisionCheckResponse:
        raise HTTPException(501)

    @app.get(
        f"{base}/assignments/{{assignment_id}}/brief", operation_id="getAssignmentBrief",
        responses={404: {"description": "Unknown assignment"}},
    )
    def get_assignment_brief(thingId: str, assignment_id: str) -> AssignmentBrief:
        return routes_assignments.get_brief(thingId, assignment_id)

    @app.post(f"{base}/handins", operation_id="createHandin")
    def create_handin(thingId: str, body: CreateHandinRequest) -> CreateHandinResponse:
        return routes_handin.create_handin(thingId, body)

    @app.post(f"{base}/handins/{{handin_id}}/submit", operation_id="submitHandin", status_code=202)
    def submit_handin(thingId: str, handin_id: str) -> SubmitHandinResponse:
        return routes_handin.submit_handin(thingId, handin_id)

    @app.post(
        f"{base}/evidence", operation_id="createEvidence",
        responses={403: {"description": "Forbidden"}},
    )
    def create_evidence(thingId: str, body: CreateEvidenceRequest) -> CreateEvidenceResponse:
        return routes_evidence.create_evidence(thingId, body)

    @app.post(f"{base}/evidence/{{evidence_id}}/dispute", operation_id="disputeEvidence", status_code=204)
    def dispute_evidence(thingId: str, evidence_id: str, body: DisputeEvidenceRequest) -> Response:
        return routes_evidence.dispute_evidence(thingId, evidence_id, body)

    return app
