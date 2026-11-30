"""Capture only the configured kinds, within the assignment's photo limits."""

from __future__ import annotations

from base64 import urlsafe_b64encode
from math import ceil
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import Lock
from uuid import uuid4

import numpy as np

from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.assignment import Assignment
from parentsense_contracts.evidence import EvidenceKind, EvidencePhoto

from ...events import EventType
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
    """Save an evidence photo to the upload queue. The observer decides whether one may be taken."""

    def __init__(self, *, queue: UploadQueue, now: Callable[[], datetime], codec: CropCodec | None = None) -> None:
        self._queue = queue
        self._now = now
        self._codec = codec
        self._lock = Lock()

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
            # The student's window starts when the photo exists on the desk, by the desk's clock.
            queued_at = self._now()
            self._queue.put_evidence(EvidenceUpload(
                photo=photo, size=len(jpeg), episode=episode, queued_at=queued_at,
                next_try=queued_at + timedelta(seconds=NOTICE_SECONDS),
            ), jpeg)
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

    @staticmethod
    def _notice_left(row: EvidenceUpload, now: datetime) -> int:
        """Whole seconds of the student's dispute window left, by the desk's own clock."""
        if row.queued_at is None or row.uploaded or row.photo.disputed:
            return 0
        left = (row.queued_at + timedelta(seconds=NOTICE_SECONDS) - now).total_seconds()
        return max(0, ceil(left))

    def list(self, assignment: Assignment | None) -> list[EvidenceView]:
        if assignment is None:
            return []
        now = self._now()
        return sorted(
            (
                EvidenceView(
                    **row.photo.model_dump(), uploaded=row.uploaded,
                    notice_seconds_left=self._notice_left(row, now),
                )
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
        self._queue.wake()
        return photo
