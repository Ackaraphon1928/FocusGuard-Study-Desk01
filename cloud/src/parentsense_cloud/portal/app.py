from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from pydantic import AwareDatetime

from parentsense_cloud.common.auth import (
    AssignmentAccess, DeviceAccess, current_user,
)
from parentsense_cloud.portal import routes_household
from parentsense_cloud.portal.views import (
    AssignmentListItem,
    CommandView,
    CreateAssignmentRequest,
    DeviceStatus,
    EvidencePhotoView,
    HandinDecisionRequest,
    HandinView,
    Report,
    SendCommandRequest,
    SettingsView,
    UpdateAssignmentRequest,
    UpdateSettingsRequest,
)
from parentsense_contracts.assignment import AssignmentState


def create_portal_app() -> FastAPI:
    app = FastAPI(
        title="ParentSense Portal API", version="1.0.0",
        dependencies=[Depends(current_user)],
    )

    app.include_router(routes_household.router)

    @app.get("/v1/devices/{thingId}/status", operation_id="getDeviceStatus")
    def get_device_status(thingId: str, device: DeviceAccess) -> DeviceStatus:
        raise HTTPException(501)

    @app.get("/v1/assignments", operation_id="listAssignments")
    def list_assignments(
        thingId: str,
        device: DeviceAccess,
        state: AssignmentState | None = None,
        from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
        to: AwareDatetime | None = None,
    ) -> list[AssignmentListItem]:
        raise HTTPException(501)

    @app.post("/v1/assignments", operation_id="createAssignment")
    def create_assignment(body: CreateAssignmentRequest) -> AssignmentListItem:
        raise HTTPException(501)

    @app.patch("/v1/assignments/{assignmentId}", operation_id="updateAssignment")
    def update_assignment(assignmentId: str, assignment: AssignmentAccess, body: UpdateAssignmentRequest) -> AssignmentListItem:
        raise HTTPException(501)

    @app.delete("/v1/assignments/{assignmentId}", operation_id="cancelAssignment", status_code=204)
    def cancel_assignment(assignmentId: str, assignment: AssignmentAccess) -> Response:
        raise HTTPException(501)

    @app.get("/v1/assignments/{assignmentId}/report", operation_id="getReport")
    def get_report(assignmentId: str, assignment: AssignmentAccess) -> Report:
        raise HTTPException(501)

    @app.get("/v1/handins/{handinId}", operation_id="getHandin")
    def get_handin(handinId: str) -> HandinView:
        raise HTTPException(501)

    @app.post("/v1/handins/{handinId}/decision", operation_id="decideHandin", status_code=204)
    def decide_handin(handinId: str, body: HandinDecisionRequest) -> Response:
        raise HTTPException(501)

    @app.get("/v1/assignments/{assignmentId}/evidence", operation_id="listEvidence")
    def list_evidence(assignmentId: str, assignment: AssignmentAccess) -> list[EvidencePhotoView]:
        raise HTTPException(501)

    @app.delete("/v1/evidence/{evidenceId}", operation_id="deleteEvidence", status_code=204)
    def delete_evidence(evidenceId: str) -> Response:
        raise HTTPException(501)

    @app.get("/v1/devices/{thingId}/settings", operation_id="getSettings")
    def get_settings(thingId: str, device: DeviceAccess) -> SettingsView:
        raise HTTPException(501)

    @app.patch("/v1/devices/{thingId}/settings", operation_id="updateSettings")
    def update_settings(thingId: str, device: DeviceAccess, body: UpdateSettingsRequest) -> SettingsView:
        raise HTTPException(501)

    @app.post("/v1/devices/{thingId}/cmd", operation_id="sendCommand")
    def send_command(thingId: str, device: DeviceAccess, body: SendCommandRequest) -> CommandView:
        raise HTTPException(501)

    @app.get("/v1/cmd/{cmdId}", operation_id="getCommand")
    def get_command(cmdId: str) -> CommandView:
        raise HTTPException(501)

    @app.get("/v1/students/{studentId}/weekly", operation_id="getWeekly")
    def get_weekly(studentId: str, week: str) -> Response:
        raise HTTPException(501)

    return app
