"""Registration and submission through the frozen device API."""

from datetime import UTC, datetime
import re
from uuid import uuid4

from boto3.dynamodb.conditions import Attr
from fastapi import HTTPException
from pydantic import ValidationError

from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import get_tables
from parentsense_cloud.device.views import (
    CreateHandinRequest, CreateHandinResponse, HandinUpload, SubmitHandinResponse,
)
from parentsense_cloud.handin.storage import (
    MAX_PHOTO_BYTES, MEDIA_URL_SECONDS, Submission, media, photo_batch_id, publish, redo_note, submissions,
)
from parentsense_contracts.assignment import LATE_WINDOW, AssignmentKind, AssignmentState, HandinMethod
from parentsense_contracts.handin import Completion, HandinVerdict

_PAGE_NAME = re.compile(r"[A-Za-z0-9_-]{1,100}\.jpg")


def now() -> datetime:
    return datetime.now(UTC)


def create_handin(thing: str, body: CreateHandinRequest) -> CreateHandinResponse:
    if body.method is HandinMethod.file:
        raise HTTPException(422, "File hand-in arrives in a later update")
    tables = get_tables()
    config = load_config()
    device = tables.devices.get(thing)
    assignment = tables.assignments.get(thing, body.assignment_id)
    if (
        device is None or device.household_id is None or device.pairing_pending
        or assignment is None or assignment.household_id != device.household_id
    ):
        raise HTTPException(404, "Unknown assignment")
    if assignment.kind is not AssignmentKind.homework or body.method not in assignment.handin_methods:
        raise HTTPException(422, "This hand-in method isn't available for this assignment")

    names = [file.name for file in body.files]
    if body.method is HandinMethod.photo:
        if not 1 <= len(names) <= 5 or len(set(names)) != len(names) or not all(
            _PAGE_NAME.fullmatch(file.name) and file.content_type == "image/jpeg"
            and 1 <= file.bytes <= MAX_PHOTO_BYTES for file in body.files
        ):
            raise HTTPException(422, "Send one to five JPEG pages of at most 10 MB each")
        handin_id = photo_batch_id(thing, body.assignment_id, assignment.attempt, names)
    else:
        if names:
            raise HTTPException(422, "Mark as done does not accept photos")
        handin_id = uuid4().hex

    rows = submissions(tables)
    submission = rows.get(handin_id)
    if submission is None:
        at = now()
        late_allowed = (
            assignment.state in {AssignmentState.ACTIVE, AssignmentState.PAUSED, AssignmentState.OVERDUE}
            and assignment.allow_late and assignment.due_by < at <= assignment.due_by + LATE_WINDOW
        )
        if assignment.state is not AssignmentState.HANDIN_PENDING and not late_allowed:
            raise HTTPException(409, "The assignment is not waiting for hand-in")
        verdict = None
        if body.method is HandinMethod.mark_done:
            verdict = HandinVerdict(
                handin_id=handin_id, method=body.method, matches_subject=None, material=None,
                completion=Completion.SELF_REPORTED, confidence=None, evidence=None,
                reuse_suspected=False, late=at > assignment.due_by,
            )
        submission = Submission(
            handin_id=handin_id, thing_id=thing, household_id=device.household_id,
            assignment_id=body.assignment_id, attempt=assignment.attempt, due_by=assignment.due_by,
            submitted_at=at, title=assignment.title, subject=assignment.subject, work_type=assignment.work_type,
            description=assignment.description, redo_note=redo_note(tables, body.assignment_id, assignment.attempt),
            method=body.method, files=body.files, note=body.note, link=body.link, event_id=str(uuid4()),
            verdict=verdict,
        )
        if not rows.put(submission, handin_id, condition=Attr("pk").not_exists()):
            submission = rows.get(handin_id)
            if submission is None:
                raise HTTPException(409, "The hand-in changed. Try again.")
    if submission.thing_id != thing or submission.household_id != device.household_id or submission.files != body.files:
        raise HTTPException(409, "The hand-in changed. Try again.")

    if submission.verdict is not None and submission.method is HandinMethod.mark_done:
        publish(tables, config, submission)
    uploads = [
        HandinUpload(
            name=file.name, max_bytes=MAX_PHOTO_BYTES,
            put_url=media().generate_presigned_url(
                "put_object",
                Params={
                    "Bucket": config.media_bucket, "Key": submission.key(file),
                    "ContentType": "image/jpeg", "ContentLength": file.bytes,
                },
                ExpiresIn=MEDIA_URL_SECONDS,
            ),
        )
        for file in submission.files
    ]
    return CreateHandinResponse(handin_id=handin_id, uploads=uploads)


def submit_handin(thing: str, handin_id: str) -> SubmitHandinResponse:
    tables = get_tables()
    device = tables.devices.get(thing)
    try:
        item = submissions(tables).get(handin_id)
    except ValidationError:
        item = None
    if (
        item is None or device is None or device.pairing_pending
        or item.thing_id != thing or device.household_id != item.household_id
    ):
        raise HTTPException(404, "Unknown hand-in")
    if item.verdict is not None:
        publish(tables, load_config(), item)
    return SubmitHandinResponse(status="CHECKING")
