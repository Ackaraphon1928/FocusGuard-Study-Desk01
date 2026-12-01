"""The local ParentSense HTTP API (spec v3 section 9): frozen shape, thin handlers.

Handlers reach the runtime through ``request.app.state.parentsense``; the router is built at
``create_app`` time, before the runtime exists. ``lock_guard`` and ``guard_settings`` are the
window-lock checks for the engine's own routes and do nothing while ParentSense is off.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Generator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, cast

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from parentsense_contracts.assignment import Assignment

from ..models import Settings
from .activity.scheduler import CheckBusy, CheckRateLimited, ChecksOff
from .activity.service import CheckNotAllowed
from .evidence.capture import EvidenceGone, EvidenceNotFound
from .handin.capture import CaptureUnavailable
from .handin.manager import HandinNotFound, MethodUnavailable
from .handin.page import PageRejected
from .lifecycle import AssignmentConflict, AssignmentManager, AssignmentNotFound
from .lock import COMFORT_FIELDS, Locked
from .pin import ADMIN_COOKIE, ADMIN_SESSION_TTL, TooManyTries
from .views import (
    AdminSession, AssignmentView, BeginHandinRequest, CheckStatus, DisputeEvidenceRequest,
    ErrorDetail, EvidenceView, FamilyRulesView, GuardianView, HandinView, LedgerView,
    NudgeView, PairingView, PinRequest, SubmitHandinRequest,
)

if TYPE_CHECKING:
    from .runtime import ParentSenseRuntime

_log = logging.getLogger(__name__)
LOCKED_DETAIL: Final = "Locked during an assignment"
Change = Callable[[str, datetime], Assignment]  # a manager action: (assignment id, now) -> assignment

_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail, "description": "Unknown assignment"},
    409: {"model": ErrorDetail, "description": "Not allowed in the assignment's current state"},
    423: {"model": ErrorDetail, "description": "Locked while an assignment is running"},
    429: {"model": ErrorDetail, "description": "Too many wrong PIN tries"},
}
_UNAUTHORIZED: dict[int | str, dict[str, Any]] = {401: {"model": ErrorDetail, "description": "Wrong PIN"}}

# Declared on the engine routes the window lock guards, whether or not ParentSense is on.
LOCKED_RESPONSE: dict[int | str, dict[str, Any]] = {423: {"model": ErrorDetail, "description": "Locked while an assignment is running"}}
SETTINGS_RESPONSES: dict[int | str, dict[str, Any]] = {
    **LOCKED_RESPONSE, 401: {"model": ErrorDetail, "description": "An admin session is required"},
}
_JPEG_RESPONSE: dict[int | str, dict[str, Any]] = {
    200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}},
}


def _runtime(request: Request) -> ParentSenseRuntime | None:
    return cast("ParentSenseRuntime | None", getattr(request.app.state, "parentsense", None))


def _required(request: Request) -> ParentSenseRuntime:
    runtime = _runtime(request)
    if runtime is None:
        raise HTTPException(status_code=404, detail="ParentSense is not enabled")
    return runtime


def _console_image(request: Request) -> None:
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    if site in {"cross-site", "same-site"} or (origin and origin.rstrip("/") != str(request.base_url).rstrip("/")):
        raise HTTPException(status_code=403, detail="This image is restricted to the Console")


def _jpeg(data: bytes) -> Response:
    return Response(
        data, media_type="image/jpeg",
        headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"},
    )


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except AssignmentNotFound as exc:
        raise HTTPException(status_code=404, detail="Unknown assignment") from exc
    except AssignmentConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except HandinNotFound as exc:
        raise HTTPException(status_code=404, detail="Unknown hand-in or page") from exc
    except EvidenceNotFound as exc:
        raise HTTPException(status_code=404, detail="Unknown evidence photo") from exc
    except EvidenceGone as exc:
        raise HTTPException(status_code=410, detail="The photo is no longer on this desk") from exc
    except (MethodUnavailable, PageRejected) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CaptureUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Locked as exc:
        raise HTTPException(status_code=423, detail=LOCKED_DETAIL) from exc
    except TooManyTries as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except CheckBusy as exc:
        raise HTTPException(status_code=409, detail="A check is already running") from exc
    except CheckRateLimited as exc:
        raise HTTPException(status_code=429, detail="Wait a minute before the next check") from exc
    except ChecksOff as exc:
        raise HTTPException(status_code=409, detail="AI checks are off for this desk") from exc
    except CheckNotAllowed as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def check_lock(request: Request, route: str) -> None:
    """423 (and a recorded violation) while a window is open; nothing while ParentSense is off.
    For a route whose guard depends on its body; the rest use ``lock_guard``."""
    runtime = _runtime(request)
    if runtime is not None:
        with _http_errors():
            runtime.lock.check(route, runtime.now())


def refuse_if_locked(request: Request) -> None:
    """423 while a window is open, without a violation: for reads that cleanup must not punish."""
    runtime = _runtime(request)
    if runtime is not None and runtime.lock.locked():
        raise HTTPException(status_code=423, detail=LOCKED_DETAIL)


def lock_guard(route: str) -> Callable[[Request], Awaitable[None]]:
    """A dependency for an engine route: 423 (and a recorded violation) while a window is open."""

    async def guard(request: Request) -> None:
        check_lock(request, route)

    return guard


def engine_changes(current: Settings, changes: Mapping[str, object]) -> dict[str, object]:
    """The keys of a settings patch that are locked: engine settings whose value really changes.

    The Console PATCHes the whole Settings object, so a key being present says nothing. Each value is
    validated like ``FocusGuardEngine.patch_settings`` does (``15`` and ``15.0`` are equal), and an
    unknown key or an invalid value counts as a change, so the lock and the PIN still refuse it
    before the engine reports the validation error.
    """
    base = current.model_dump()
    locked: dict[str, object] = {}
    for key, value in changes.items():
        if key in COMFORT_FIELDS:
            continue
        try:
            changed = getattr(Settings.model_validate({**base, key: value}), key) != getattr(current, key)
        except (AttributeError, ValidationError):
            changed = True
        if changed:
            locked[key] = value
    return locked


def guard_settings(request: Request, changes: dict[str, object], current: Settings) -> None:
    """``PATCH /api/settings``: 423 for changed engine keys in a window, 401 without an admin session once a PIN is set."""
    runtime = _runtime(request)
    if runtime is None:
        return
    now = runtime.now()
    locked = engine_changes(current, changes)
    with _http_errors():
        runtime.lock.check_settings_patch(locked, now)
    if not locked or not runtime.pins.is_set():
        return
    if not runtime.sessions.valid(request.cookies.get(ADMIN_COOKIE), now):
        raise HTTPException(status_code=401, detail="Unlock the Console with the PIN first")


def build_router() -> APIRouter:
    router = APIRouter(responses=_ERRORS)

    @router.get("/api/assignments", response_model=list[AssignmentView], operation_id="listAssignments")
    async def list_assignments(request: Request):
        runtime = _required(request)
        return [runtime.assignment_view(a) for a in runtime.manager.list()]

    def action(path: str, operation_id: str, name: str, change: Callable[[AssignmentManager], Change]) -> None:
        async def handler(assignment_id: str, request: Request):
            runtime = _required(request)
            with _http_errors():
                changed = change(runtime.manager)(assignment_id, runtime.now())
            return runtime.assignment_view(changed)

        handler.__name__ = name  # FastAPI derives the summary from the function name
        router.post(path, response_model=AssignmentView, operation_id=operation_id)(handler)

    action("/api/assignments/{assignment_id}/seen", "markSeen", "mark_seen", lambda m: m.mark_seen)

    @router.post("/api/assignments/{assignment_id}/start", response_model=AssignmentView, operation_id="startAssignment")
    async def start_assignment(assignment_id: str, request: Request):
        runtime = _required(request)
        with _http_errors():
            started = await runtime.start(assignment_id)
        return runtime.assignment_view(started)

    action("/api/assignments/{assignment_id}/pause", "pauseAssignment", "pause_assignment", lambda m: m.pause)
    action("/api/assignments/{assignment_id}/resume", "resumeAssignment", "resume_assignment", lambda m: m.resume)
    action("/api/assignments/{assignment_id}/finish", "finishAssignment", "finish_assignment", lambda m: m.finish)

    @router.get("/api/assignments/{assignment_id}/ledger", response_model=LedgerView, operation_id="getLedger")
    async def get_ledger(assignment_id: str, request: Request):
        with _http_errors():
            return _required(request).ledger_view(assignment_id)

    @router.get("/api/family-rules", response_model=FamilyRulesView, operation_id="getFamilyRules")
    async def get_family_rules(request: Request):
        runtime = _required(request)
        return FamilyRulesView(rules=runtime.family_rules(), locked=runtime.lock.locked(), paired=False)

    @router.get("/api/guardian-view", response_model=GuardianView, operation_id="getGuardianView")
    async def get_guardian_view(request: Request):
        return _required(request).guardian_view()

    @router.get("/api/pairing", response_model=PairingView, operation_id="getPairing")
    async def get_pairing(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        rotate = request.headers.get("X-ParentSense-New-Code") == "true"
        return _required(request).pairing_view(rotate=rotate)

    @router.get("/api/nudges/latest", response_model=NudgeView | None, operation_id="getLatestNudge")
    async def get_latest_nudge(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return _required(request).latest_nudge()

    @router.post("/api/checks/now", status_code=202, response_model=CheckStatus, operation_id="checkNow")
    async def check_now(request: Request):
        runtime = _required(request)
        with _http_errors():
            return runtime.check_now()

    @router.get("/api/checks/current", response_model=CheckStatus, operation_id="getCurrentCheck")
    async def get_current_check(request: Request):
        return _required(request).current_check()

    @router.post("/api/assignments/{assignment_id}/handin", response_model=HandinView, operation_id="beginHandin")
    def begin_handin(assignment_id: str, body: BeginHandinRequest, request: Request) -> HandinView:
        runtime = _required(request)
        with _http_errors():
            return runtime.handin.begin(assignment_id, body.method, runtime.now())

    @router.delete("/api/assignments/{assignment_id}/handin", status_code=204, response_class=Response, operation_id="cancelHandin")
    def cancel_handin(assignment_id: str, request: Request) -> Response:
        runtime = _required(request)
        with _http_errors():
            runtime.handin.cancel(assignment_id, runtime.now())
        return Response(status_code=204)

    @router.post("/api/handin/{handin_id}/capture", response_model=HandinView, operation_id="captureHandinPage")
    def capture_handin_page(handin_id: str, request: Request) -> HandinView:
        runtime = _required(request)
        with _http_errors():
            return runtime.handin.capture(handin_id, runtime.handin_frame(), runtime.now())

    @router.get("/api/handin/{handin_id}/pages/{n}", response_class=Response, responses=_JPEG_RESPONSE, operation_id="getHandinPage")
    def get_handin_page(handin_id: str, n: int, request: Request) -> Response:
        _console_image(request)
        with _http_errors():
            return _jpeg(_required(request).handin.page(handin_id, n))

    @router.delete("/api/handin/{handin_id}/pages/{n}", status_code=204, response_class=Response, operation_id="deleteHandinPage")
    def delete_handin_page(handin_id: str, n: int, request: Request) -> Response:
        with _http_errors():
            _required(request).handin.delete_page(handin_id, n)
        return Response(status_code=204)

    @router.post("/api/handin/{handin_id}/submit", response_model=HandinView, operation_id="submitHandin")
    def submit_handin(handin_id: str, body: SubmitHandinRequest, request: Request) -> HandinView:
        runtime = _required(request)
        with _http_errors():
            return runtime.handin.submit(handin_id, body.note, body.link, runtime.now())

    @router.get("/api/handin/preview", response_class=Response, responses=_JPEG_RESPONSE, operation_id="getHandinPreview")
    def get_handin_preview(request: Request) -> Response:
        _console_image(request)
        runtime = _required(request)
        with _http_errors():
            return _jpeg(runtime.handin.preview(runtime.handin_frame))

    @router.get("/api/handin/{handin_id}", response_model=HandinView, operation_id="getHandin")
    def get_handin(handin_id: str, request: Request) -> HandinView:
        with _http_errors():
            return _required(request).handin.get(handin_id)

    @router.get("/api/evidence", response_model=list[EvidenceView], operation_id="listEvidence")
    def list_evidence(request: Request) -> list[EvidenceView]:
        runtime = _required(request)
        return runtime.evidence.list(runtime.manager.active() or runtime.manager.locking())

    @router.get(
        "/api/evidence/{evidence_id}/image",
        response_class=Response,
        responses={**_JPEG_RESPONSE, 410: {"model": ErrorDetail, "description": "Photo has been uploaded"}},
        operation_id="getEvidenceImage",
    )
    def get_evidence_image(evidence_id: str, request: Request) -> Response:
        _console_image(request)
        with _http_errors():
            return _jpeg(_required(request).evidence.image(evidence_id))

    @router.post("/api/evidence/{evidence_id}/dispute", status_code=204, response_class=Response, operation_id="disputeEvidence")
    def dispute_evidence(evidence_id: str, body: DisputeEvidenceRequest, request: Request) -> Response:
        runtime = _required(request)
        with _http_errors():
            runtime.evidence.dispute(evidence_id, body.note, runtime.now())
        return Response(status_code=204)

    @router.post("/api/admin/pin", status_code=204, response_class=Response, operation_id="setPin")
    async def set_pin(body: PinRequest, request: Request):
        runtime = _required(request)
        with _http_errors():
            if runtime.lock.locked():  # the Console is not an admin surface in a window; no violation
                raise Locked("POST /api/admin/pin")
            runtime.pins.set_pin(body.pin)
        return Response(status_code=204)

    @router.post("/api/admin/unlock", response_model=AdminSession, responses=_UNAUTHORIZED, operation_id="adminUnlock")
    async def admin_unlock(body: PinRequest, request: Request, response: Response):
        runtime = _required(request)
        now = runtime.now()
        with _http_errors():
            if runtime.lock.locked():  # the lock holds even for the admin; a guardian's PIN is no violation
                raise Locked("POST /api/admin/unlock")
            if not runtime.pins.is_set():  # nothing to guess: not a wrong try, so not rate limited
                raise HTTPException(status_code=409, detail="No PIN set")
            try:
                correct = runtime.pins.verify(body.pin, now)
            except TooManyTries:
                _log.info("admin unlock refused: too many wrong PINs")
                raise
            if not correct:
                _log.info("admin unlock failed: wrong PIN")
                raise HTTPException(status_code=401, detail="Wrong PIN")
        _log.info("admin unlocked")
        token, expires = runtime.sessions.issue(now)
        response.set_cookie(
            ADMIN_COOKIE, token, max_age=int(ADMIN_SESSION_TTL.total_seconds()), path="/api",
            httponly=True, samesite="strict",
        )
        return AdminSession(expires_at=expires)

    return router
