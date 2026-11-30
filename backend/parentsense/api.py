"""The local ParentSense HTTP API. Frozen shape; handlers are filled in by later tasks."""

from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException, Response

from .views import (
    AdminSession, AssignmentView, ErrorDetail, FamilyRulesView, GuardianView, LedgerView,
    PairingView, PinRequest,
)

_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail, "description": "Unknown assignment"},
    409: {"model": ErrorDetail, "description": "Not allowed in the assignment's current state"},
    423: {"model": ErrorDetail, "description": "Locked while an assignment is running"},
    429: {"model": ErrorDetail, "description": "Too many wrong PIN tries"},
}
_UNAUTHORIZED: dict[int | str, dict[str, Any]] = {401: {"model": ErrorDetail, "description": "Wrong PIN"}}


def _not_implemented() -> NoReturn:
    raise HTTPException(status_code=501, detail="Not implemented yet")


def build_router() -> APIRouter:
    router = APIRouter(responses=_ERRORS)

    @router.get("/api/assignments", response_model=list[AssignmentView], operation_id="listAssignments")
    async def list_assignments():
        _not_implemented()

    @router.post("/api/assignments/{assignment_id}/seen", response_model=AssignmentView, operation_id="markSeen")
    async def mark_seen(assignment_id: str):
        _not_implemented()

    @router.post("/api/assignments/{assignment_id}/start", response_model=AssignmentView, operation_id="startAssignment")
    async def start_assignment(assignment_id: str):
        _not_implemented()

    @router.post("/api/assignments/{assignment_id}/pause", response_model=AssignmentView, operation_id="pauseAssignment")
    async def pause_assignment(assignment_id: str):
        _not_implemented()

    @router.post("/api/assignments/{assignment_id}/resume", response_model=AssignmentView, operation_id="resumeAssignment")
    async def resume_assignment(assignment_id: str):
        _not_implemented()

    @router.post("/api/assignments/{assignment_id}/finish", response_model=AssignmentView, operation_id="finishAssignment")
    async def finish_assignment(assignment_id: str):
        _not_implemented()

    @router.get("/api/assignments/{assignment_id}/ledger", response_model=LedgerView, operation_id="getLedger")
    async def get_ledger(assignment_id: str):
        _not_implemented()

    @router.get("/api/family-rules", response_model=FamilyRulesView, operation_id="getFamilyRules")
    async def get_family_rules():
        _not_implemented()

    @router.get("/api/guardian-view", response_model=GuardianView, operation_id="getGuardianView")
    async def get_guardian_view():
        _not_implemented()

    @router.get("/api/pairing", response_model=PairingView, operation_id="getPairing")
    async def get_pairing():
        _not_implemented()

    @router.post("/api/admin/pin", status_code=204, response_class=Response, operation_id="setPin")
    async def set_pin(body: PinRequest):
        _not_implemented()

    @router.post("/api/admin/unlock", response_model=AdminSession, responses=_UNAUTHORIZED, operation_id="adminUnlock")
    async def admin_unlock(body: PinRequest):
        _not_implemented()

    return router
