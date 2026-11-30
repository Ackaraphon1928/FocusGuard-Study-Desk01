"""Household-scoped photo links and deletion."""

from datetime import UTC, datetime

from botocore.exceptions import ClientError
from fastapi import Response
from pydantic import ValidationError

from parentsense_cloud.common.auth import require_assignment
from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import AssignmentRow, AuditRow, Tables, timestamp
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.device.routes_evidence import evidence_key, evidence_ref
from parentsense_cloud.handin.storage import MEDIA_URL_SECONDS, media, submissions
from parentsense_cloud.portal.views import EvidencePhotoView, HandinDownload, HandinView


def _url(bucket: str, key: str) -> str | None:
    client = media()
    try:
        client.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"403", "404", "NotFound", "AccessDenied"}:
            return None
        raise
    return client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": bucket, "Key": key, "ResponseCacheControl": "no-store",
            "ResponseContentType": "image/jpeg",
        },
        ExpiresIn=MEDIA_URL_SECONDS,
    )


def photos(assignment: AssignmentRow, tables: Tables, *, attempt: int | None = None) -> list[EvidencePhotoView]:
    bucket = load_config().media_bucket
    return [
        EvidencePhotoView(**dict(photo), url=_url(bucket, evidence_key(assignment.household_id, photo)))
        for photo in sorted(tables.evidence.query(assignment.assignment_id), key=lambda item: item.at)
        if attempt is None or photo.attempt == attempt
    ]


def get_handin(handin_id: str, user: str, tables: Tables) -> HandinView:
    handin = tables.handins.get(handin_id)
    if handin is None:
        raise NotFoundError()
    assignment = require_assignment(handin.assignment_id, user, tables)
    try:
        submission = submissions(tables).get(handin_id)
    except ValidationError:
        submission = None
    files: list[HandinDownload] = []
    if submission is not None:
        if submission.household_id != assignment.household_id or submission.thing_id != assignment.thing_id:
            raise NotFoundError()
        bucket = load_config().media_bucket
        for file in submission.files:
            url = _url(bucket, submission.key(file))
            if url is not None:
                files.append(HandinDownload(name=file.name, url=url))
    return HandinView(handin_id=handin_id, verdict=handin.verdict, files=files)


def delete_evidence(evidence_id: str, user: str, tables: Tables) -> Response:
    assignment_id, _ = evidence_ref(evidence_id)
    assignment = require_assignment(assignment_id, user, tables)
    photo = tables.evidence.get(assignment_id, evidence_id)
    if photo is None:
        raise NotFoundError()
    media().delete_object(Bucket=load_config().media_bucket, Key=evidence_key(assignment.household_id, photo))
    at = datetime.now(UTC)
    tables.audit.put(AuditRow(action="delete_evidence", at=at), assignment.household_id, f"{timestamp(at)}#{evidence_id}")
    tables.evidence.table.delete_item(Key={"pk": assignment_id, "sk": evidence_id})
    return Response(status_code=204)
