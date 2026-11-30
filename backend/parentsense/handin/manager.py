"""Local hand-in state and in-memory pages awaiting student confirmation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from threading import RLock
from uuid import uuid4

from parentsense_contracts.assignment import LATE_WINDOW, AssignmentState, HandinMethod, can_transition

from ...vision.contract import BGRImage
from ..activity.crop import CropCodec
from ..lifecycle import AssignmentConflict, AssignmentManager, AssignmentNotFound
from ..views import HandinView
from .capture import CaptureUnavailable, preview_region
from .page import PageCrop, PageRejected, find_page, has_face, page_jpeg
from .sync import HandinSync


class MethodUnavailable(ValueError):
    """This hand-in method is unavailable."""


class HandinNotFound(LookupError):
    """No draft or page matches the local identifier."""


@dataclass
class _Handin:
    view: HandinView
    attempt: int
    pages: list[bytes] = field(default_factory=list[bytes], repr=False)


class HandinManager:
    def __init__(
        self,
        assignments: AssignmentManager,
        *,
        sync: HandinSync,
        hold_pan: Callable[[], None],
        release: Callable[[], None],
        page_detector: Callable[[BGRImage], PageCrop | None] = find_page,
        face_detector: Callable[[BGRImage], bool] = has_face,
        codec: CropCodec | None = None,
    ) -> None:
        self._assignments = assignments
        self._sync = sync
        self._hold_pan = hold_pan
        self._release = release
        self._page_detector = page_detector
        self._face_detector = face_detector
        self._codec = codec
        self._lock = RLock()
        self._handins: dict[str, _Handin] = {}
        self._capturing: str | None = None

    def begin(self, assignment_id: str, method: HandinMethod, now: datetime) -> HandinView:
        if method is HandinMethod.file:
            raise MethodUnavailable("File hand-in arrives in a later update")
        with self._lock:
            assignment = next((a for a in self._assignments.list() if a.assignment_id == assignment_id), None)
            if assignment is None:
                raise AssignmentNotFound(assignment_id)
            replacing = assignment.state is AssignmentState.HANDIN_PENDING and method is HandinMethod.mark_done
            if not replacing and not can_transition(assignment.state, AssignmentState.HANDIN_PENDING):
                raise AssignmentConflict("This assignment isn't ready for hand-in")
            if assignment.state is AssignmentState.OVERDUE and (
                not assignment.allow_late or now > assignment.due_by + LATE_WINDOW
            ):
                raise AssignmentConflict("The late window has closed.")
            if method not in assignment.handin_methods:
                raise MethodUnavailable("This hand-in method isn't available for this assignment")
            if replacing and not self._sync.replace_failed_photo(assignment_id, assignment.attempt):
                raise AssignmentConflict("This assignment already has a hand-in in progress")
            photo = method is HandinMethod.photo
            if photo:
                if self._capturing is not None:
                    raise AssignmentConflict("Another photo hand-in is open")
                try:
                    self._hold_pan()
                except OSError as exc:
                    raise CaptureUnavailable("The camera couldn't stop tracking") from exc
            try:
                if not replacing:
                    self._assignments.begin_handin(assignment_id, now)
            except Exception:
                if photo:
                    self._release()
                raise
            view = HandinView(
                handin_id=uuid4().hex, assignment_id=assignment_id, method=method,
                pages=0, status="capturing", error=None, verdict=None,
            )
            self._handins[view.handin_id] = _Handin(view, assignment.attempt)
            if photo:
                self._capturing = view.handin_id
            return view

    def _draft(self, handin_id: str) -> _Handin:
        handin = self._get(handin_id)
        if handin.view.status != "capturing":
            raise AssignmentConflict("This hand-in is already submitted for upload")
        if not any(
            a.assignment_id == handin.view.assignment_id
            and a.attempt == handin.attempt
            and a.state is AssignmentState.HANDIN_PENDING
            for a in self._assignments.list()
        ):
            raise AssignmentConflict("This assignment isn't waiting for a hand-in")
        return handin

    def get(self, handin_id: str) -> HandinView:
        with self._lock:
            draft = self._handins.get(handin_id)
            if draft is not None:
                return draft.view
            view = self._sync.get(handin_id)
            if view is None:
                raise HandinNotFound(handin_id)
            return view

    def _get(self, handin_id: str) -> _Handin:
        try:
            return self._handins[handin_id]
        except KeyError as exc:
            raise HandinNotFound(handin_id) from exc

    def _capture_frame(self, frame: BGRImage | None) -> BGRImage:
        if frame is None:
            raise CaptureUnavailable("The camera view isn't ready")
        return frame

    def preview(self, frame: Callable[[], BGRImage | None]) -> bytes:
        with self._lock:
            if self._capturing is None:
                raise AssignmentConflict("Photo capture isn't open")
            self._draft(self._capturing)
            region = preview_region(self._capture_frame(frame()))
            if self._face_detector(region):
                raise PageRejected("Keep faces out of the camera view.")
            return page_jpeg(region, self._codec)

    def capture(self, handin_id: str, frame: BGRImage | None, now: datetime) -> HandinView:
        with self._lock:
            handin = self._draft(handin_id)
            if self._capturing != handin_id:
                raise AssignmentConflict("Photo capture isn't open")
            if len(handin.pages) >= 5:
                raise AssignmentConflict("You can hand in up to five pages")
            full_frame = self._capture_frame(frame)
            page = self._page_detector(full_frame)
            image = page.image if page is not None else preview_region(full_frame)
            if self._face_detector(image):
                raise PageRejected("Keep faces out of the camera view.")
            handin.pages.append(page_jpeg(image, self._codec))
            handin.view = handin.view.model_copy(update={"pages": len(handin.pages)})
            return handin.view

    @staticmethod
    def _page_index(handin: _Handin, number: int) -> int:
        if not 1 <= number <= len(handin.pages):
            raise HandinNotFound(number)
        return number - 1

    def page(self, handin_id: str, number: int) -> bytes:
        with self._lock:
            handin = self._draft(handin_id)
            return handin.pages[self._page_index(handin, number)]

    def delete_page(self, handin_id: str, number: int) -> None:
        with self._lock:
            handin = self._draft(handin_id)
            del handin.pages[self._page_index(handin, number)]
            handin.view = handin.view.model_copy(update={"pages": len(handin.pages)})

    def submit(self, handin_id: str, note: str | None, link: str | None, now: datetime) -> HandinView:
        with self._lock:
            if handin_id not in self._handins:
                existing = self.get(handin_id)
                if existing.status == "failed":
                    retry = self._sync.retry(handin_id)
                    if retry is not None:
                        return retry
                raise AssignmentConflict("This hand-in is already submitted for upload")
            handin = self._draft(handin_id)
            if handin.view.method is HandinMethod.photo and not handin.pages:
                raise AssignmentConflict("Take at least one photo")
            queued = handin.view.model_copy(update={"status": "queued"})
            self._sync.submit(queued, handin.attempt, tuple(handin.pages), note, link)
            del self._handins[handin_id]
            self._release_capture(handin_id)
            return queued

    def _release_capture(self, handin_id: str) -> None:
        if handin_id == self._capturing:
            self._capturing = None
            self._release()

    def capturing(self) -> bool:
        return self._capturing is not None

    def cancel(self, assignment_id: str, now: datetime) -> None:
        with self._lock:
            self._sync.cancel(assignment_id, now)
            for handin_id, handin in tuple(self._handins.items()):
                if handin.view.assignment_id == assignment_id:
                    del self._handins[handin_id]
                    self._release_capture(handin_id)

    def close(self) -> None:
        with self._lock:
            if self._capturing is not None:
                self._release_capture(self._capturing)
            self._handins.clear()
