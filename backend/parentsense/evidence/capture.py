"""Capture only the configured kinds, within the assignment's photo limits."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock
from uuid import uuid4

import numpy as np

from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.evidence import EvidenceKind, EvidencePhoto
from parentsense_contracts.family import EvidencePhotoRules

from ...events import EventType
from ...models import EventRecord
from ...vision.contract import BGRImage
from ..activity.crop import CropCodec, Cv2Codec
from ..uploads.queue import EvidenceUpload, UploadQueue
from ..views import EvidenceView

OFF_TASK = frozenset({ActivityLabel.PHONE_IN_USE, ActivityLabel.HEAD_DOWN, ActivityLabel.OTHER})
POSTURE = frozenset({EventType.POSTURE_WARNING, EventType.LEAN_WARNING})
NOTICE_SECONDS = 8
_SIZE = 524_288


class EvidenceNotFound(LookupError):
    pass


class EvidenceGone(LookupError):
    pass


class EvidenceCapture:
    def __init__(
        self, *, rules_at_start: Callable[[], EvidencePhotoRules], frames: Callable[[], BGRImage | None],
        queue: UploadQueue, notify: Callable[[EvidencePhoto], None] | None = None,
        codec: CropCodec | None = None, capturing: Callable[[], bool] | None = None,
    ) -> None:
        self._rules_at_start = rules_at_start
        self._frames = frames
        self._queue = queue
        self._notify = notify
        self._codec = codec
        self._capturing = capturing or (lambda: False)
        self._lock = Lock()
        self._rules: dict[tuple[str, int], EvidencePhotoRules] = {}

    def begin(self, assignment: Assignment) -> EvidencePhotoRules:
        return self._rules.setdefault((assignment.assignment_id, assignment.attempt), self._rules_at_start())

    def on_episode(self, assignment: Assignment, label: ActivityLabel, now: datetime) -> EvidencePhoto | None:
        if label not in OFF_TASK or assignment.state is not AssignmentState.ACTIVE or self._capturing():
            return None
        return self._from_input(assignment, EvidenceKind.off_task, label.value, now)

    def on_warning(self, assignment: Assignment, event: EventRecord, now: datetime) -> EvidencePhoto | None:
        label = event["event_type"]
        if label not in POSTURE or assignment.state is not AssignmentState.ACTIVE or self._capturing():
            return None
        return self._from_input(assignment, EvidenceKind.posture, label, now)

    def _from_input(self, assignment: Assignment, kind: EvidenceKind, label: str, now: datetime) -> EvidencePhoto | None:
        rules = self.begin(assignment)
        if not getattr(rules, kind.value):
            return None
        frame = self._frames()
        if frame is None:
            return None
        return self.capture(assignment.assignment_id, assignment.attempt, kind, label, now, frame)

    def capture(
        self, assignment_id: str, attempt: int, kind: EvidenceKind, label: str,
        now: datetime, frame: BGRImage, *, episode: str | None = None,
    ) -> EvidencePhoto | None:
        with self._lock:
            seen = [row for row in self._queue.evidence_items() if row.photo.assignment_id == assignment_id]
            if len(seen) >= 20 or any(
                row.photo.kind is kind and (
                    now < row.photo.at + timedelta(minutes=5)
                    or (episode is not None and row.episode == episode and row.photo.attempt == attempt)
                )
                for row in seen
            ):
                return None
            jpeg = self._jpeg(frame)
            if jpeg is None:
                return None
            encoded = urlsafe_b64encode(assignment_id.encode()).decode().rstrip("=")
            photo = EvidencePhoto(
                evidence_id=f"ev-{uuid4().hex}--{attempt}--{encoded}", assignment_id=assignment_id,
                attempt=attempt, kind=kind, label=label, at=now,
            )
            self._queue.put_evidence(EvidenceUpload(
                photo=photo, size=len(jpeg), episode=episode, next_try=now + timedelta(seconds=NOTICE_SECONDS),
            ), jpeg)
        if self._notify is not None:
            self._notify(photo)
        return photo

    def _jpeg(self, frame: BGRImage) -> bytes | None:
        height, width = frame.shape[:2]
        if height == 0 or width == 0:
            return None
        codec = self._codec or Cv2Codec()
        image = np.ascontiguousarray(frame)
        scale = min(1.0, 1280 / max(height, width))
        for _ in range(8):
            size = (max(1, round(width * scale)), max(1, round(height * scale)))
            resized = codec.resize(image, size) if size != (width, height) else image
            jpeg = codec.encode(resized, 70)
            if 0 < len(jpeg) <= _SIZE:
                return jpeg
            scale *= 0.75
        return None

    def list(self, assignment: Assignment | None) -> list[EvidenceView]:
        if assignment is None:
            return []
        return sorted(
            (
                EvidenceView(**row.photo.model_dump(), uploaded=row.uploaded)
                for row in self._queue.evidence_items()
                if not row.rejected and row.photo.assignment_id == assignment.assignment_id
                and row.photo.attempt == assignment.attempt
            ),
            key=lambda photo: photo.at,
            reverse=True,
        )

    def image(self, evidence_id: str) -> bytes:
        row = self._queue.get_evidence(evidence_id)
        if row is None or row.rejected:
            raise EvidenceNotFound(evidence_id)
        try:
            return self._queue.evidence_jpeg(evidence_id)
        except FileNotFoundError as exc:
            raise EvidenceGone(evidence_id) from exc

    def dispute(self, evidence_id: str, note: str, now: datetime) -> EvidencePhoto:
        row = self._queue.get_evidence(evidence_id)
        if row is None or row.rejected:
            raise EvidenceNotFound(evidence_id)
        photo = row.photo.model_copy(update={"disputed": True, "dispute_note": note})
        changes: dict[str, object] = {"photo": photo}
        if row.uploaded:
            changes["next_try"] = now
        if self._queue.update_evidence(evidence_id, **changes) is None:
            raise EvidenceNotFound(evidence_id)
        return photo
