"""Register evidence photos and disputes without changing the device API schema."""

from base64 import b64decode
from binascii import Error as Base64Error
import re

from boto3.dynamodb.conditions import Attr
from fastapi import HTTPException, Response

from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import get_tables
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.device.views import CreateEvidenceRequest, CreateEvidenceResponse, DisputeEvidenceRequest
from parentsense_cloud.handin.storage import MEDIA_URL_SECONDS, media
from parentsense_contracts.evidence import EvidencePhoto

MAX_BYTES = 524_288
# The only 403 that makes the desk discard a photo: the guardian turned this kind off.
VETO = "This kind of evidence photo is off"
_REF = re.compile(r"ev-[0-9a-f]{32}--([1-9][0-9]{0,7})--([A-Za-z0-9_-]{1,90})")


def evidence_ref(evidence_id: str) -> tuple[str, int]:
    match = _REF.fullmatch(evidence_id)
    if match is None:
        raise NotFoundError()
    attempt, encoded = match.groups()
    try:
        assignment = b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True).decode()
    except (Base64Error, UnicodeDecodeError):
        raise NotFoundError() from None
    return assignment, int(attempt)


def evidence_key(household: str, photo: EvidencePhoto) -> str:
    return f"evidence/{household}/{photo.assignment_id}/{photo.evidence_id}.jpg"


def create_evidence(thing: str, body: CreateEvidenceRequest) -> CreateEvidenceResponse:
    tables = get_tables()
    device = tables.devices.get(thing)
    if device is None or device.household_id is None or device.pairing_pending or device.family is None:
        # Not a veto: the desk keeps the photo and asks again once pairing and the rules have reached us.
        raise HTTPException(409, "This desk is not ready for evidence photos yet")
    if not getattr(device.family.evidence_photos, body.kind.value):
        raise HTTPException(403, VETO)
    assignment = tables.assignments.get(thing, body.assignment_id)
    assignment_id, attempt = evidence_ref(body.evidence_id)
    if (
        assignment is None or assignment.household_id != device.household_id
        or assignment_id != body.assignment_id or attempt > assignment.attempt
    ):
        raise NotFoundError()
    if body.bytes > MAX_BYTES or len(body.label) > 80:
        raise HTTPException(422, "Send a JPEG of at most 512 KB")
    photo = EvidencePhoto(
        evidence_id=body.evidence_id, assignment_id=assignment_id, attempt=attempt,
        kind=body.kind, label=body.label, at=body.at,
    )
    if not tables.evidence.put(photo, assignment_id, photo.evidence_id, condition=Attr("pk").not_exists()):
        registered = tables.evidence.get(assignment_id, photo.evidence_id)
        if registered is None or registered.model_dump(exclude={"disputed", "dispute_note"}) != photo.model_dump(
            exclude={"disputed", "dispute_note"},
        ):
            raise HTTPException(409, "The evidence photo changed")
    url = media().generate_presigned_url(
        "put_object",
        Params={
            "Bucket": load_config().media_bucket, "Key": evidence_key(device.household_id, photo),
            "ContentType": "image/jpeg", "ContentLength": body.bytes,
        },
        ExpiresIn=MEDIA_URL_SECONDS,
    )
    return CreateEvidenceResponse(put_url=url, max_bytes=MAX_BYTES)


def dispute_evidence(thing: str, evidence_id: str, body: DisputeEvidenceRequest) -> Response:
    tables = get_tables()
    assignment_id, _ = evidence_ref(evidence_id)
    assignment = tables.assignments.get(thing, assignment_id)
    device = tables.devices.get(thing)
    if (
        assignment is None or device is None or device.household_id is None or device.pairing_pending
        or device.household_id != assignment.household_id
    ):
        raise NotFoundError()
    table = tables.evidence.table
    try:
        table.update_item(
            Key={"pk": assignment_id, "sk": evidence_id},
            UpdateExpression="SET disputed = :yes, dispute_note = :note",
            ExpressionAttributeValues={":yes": True, ":note": body.note},
            ConditionExpression=Attr("pk").exists(),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise NotFoundError() from None
    return Response(status_code=204)
