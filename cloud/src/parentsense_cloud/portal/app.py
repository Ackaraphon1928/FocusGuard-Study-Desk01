from fastapi import Depends, FastAPI, HTTPException, Response

from parentsense_cloud.common.auth import (
    AssignmentAccess, DeviceAccess, current_user,
)
from parentsense_cloud.portal import routes_assignments, routes_household, routes_settings
from parentsense_cloud.portal.views import (
    CommandView,
    DeviceStatus,
    EvidencePhotoView,
    HandinView,
    Report,
    SendCommandRequest,
)


def create_portal_app() -> FastAPI:
    app = FastAPI(
        title="ParentSense Portal API", version="1.0.0",
        dependencies=[Depends(current_user)],
    )

    app.include_router(routes_household.router)
    app.include_router(routes_assignments.router)
    app.include_router(routes_settings.router)

    @app.get("/v1/devices/{thingId}/status", operation_id="getDeviceStatus")
    def get_device_status(thingId: str, device: DeviceAccess) -> DeviceStatus:
        raise HTTPException(501)

    @app.get("/v1/assignments/{assignmentId}/report", operation_id="getReport")
    def get_report(assignmentId: str, assignment: AssignmentAccess) -> Report:
        raise HTTPException(501)

    @app.get("/v1/handins/{handinId}", operation_id="getHandin")
    def get_handin(handinId: str) -> HandinView:
        raise HTTPException(501)

    @app.get("/v1/assignments/{assignmentId}/evidence", operation_id="listEvidence")
    def list_evidence(assignmentId: str, assignment: AssignmentAccess) -> list[EvidencePhotoView]:
        raise HTTPException(501)

    @app.delete("/v1/evidence/{evidenceId}", operation_id="deleteEvidence", status_code=204)
    def delete_evidence(evidenceId: str) -> Response:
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
