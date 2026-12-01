"""Process an S3 notification once every expected homework page is available."""

from __future__ import annotations

import logging
import time
from typing import Any, cast
from urllib.parse import unquote_plus
from uuid import uuid4

from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError
from pydantic import BaseModel, Field, ValidationError

from parentsense_cloud.common.config import CloudConfig, load_config
from parentsense_cloud.common.ddb import Tables, get_tables, model_item
from parentsense_cloud.common.gemini import GeminiUnavailable, generate
from parentsense_cloud.handin.prompt import Answer, SYSTEM_PROMPT, UNCLEAR, UNAVAILABLE, build_context
from parentsense_cloud.handin.storage import MAX_PHOTO_BYTES, Submission, media, publish, submissions
from parentsense_contracts.assignment import HandinMethod
from parentsense_contracts.handin import Completion, HandinVerdict

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


class _Object(BaseModel):
    key: str


class _Bucket(BaseModel):
    name: str


class _S3(BaseModel):
    bucket: _Bucket
    object: _Object


class _Record(BaseModel):
    s3: _S3


class _Event(BaseModel):
    records: list[_Record] = Field(alias="Records")


def _read_pages(config: CloudConfig, job: Submission) -> list[bytes] | None:
    pages: list[bytes] = []
    for file in job.files:
        try:
            response = media().get_object(Bucket=config.media_bucket, Key=job.key(file))
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in {"AccessDenied", "NoSuchKey", "404"}:
                # Without ListBucket, a page that has not arrived can produce 403.
                return None
            raise
        with response["Body"] as stream:
            data = cast(bytes, stream.read(MAX_PHOTO_BYTES + 1))
        valid = (
            response.get("ContentType") == "image/jpeg"
            and len(data) == file.bytes <= MAX_PHOTO_BYTES
            and data.startswith(b"\xff\xd8")
        )
        pages.append(data if valid else b"")
    return pages


def _evaluate(tables: Tables, config: CloudConfig, job: Submission) -> None:
    if job.verdict is not None:
        publish(tables, config, job)
        return
    pages = _read_pages(config, job)
    if pages is None:
        return
    table = tables.handins.table
    lease = str(uuid4())
    second = int(time.time())
    try:
        table.update_item(
            Key={"pk": job.handin_id}, UpdateExpression="SET claim_id = :claim, claim_until = :until",
            ExpressionAttributeValues={":claim": lease, ":until": second + 65},
            ConditionExpression=(
                Attr("verdict").eq(None)
                & (Attr("claim_until").not_exists() | Attr("claim_until").lte(second))
            ),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return

    began = time.monotonic()
    try:
        details = build_context(
            title=job.title, subject=job.subject, work_type=job.work_type.value,
            description=job.description, redo_note=job.redo_note,
        )
        answer = UNCLEAR
        if pages and all(pages):
            try:
                answer = generate(
                    config, system_prompt=SYSTEM_PROMPT, context=details, images=pages, schema=Answer, timeout=25,
                ) or UNCLEAR
            except GeminiUnavailable:
                answer = UNAVAILABLE
        verdict = HandinVerdict(
            handin_id=job.handin_id, method=HandinMethod.photo,
            matches_subject=answer.matches_subject, material=answer.material, completion=Completion(answer.completion),
            confidence=answer.confidence, evidence=answer.evidence,
            reuse_suspected=False, late=job.submitted_at > job.due_by,
        )
        table.update_item(
            Key={"pk": job.handin_id}, UpdateExpression="SET verdict = :verdict REMOVE claim_id, claim_until",
            ExpressionAttributeValues={":verdict": model_item(verdict)},
            ConditionExpression=Attr("claim_id").eq(lease),
        )
    except Exception:
        try:
            table.update_item(
                Key={"pk": job.handin_id}, UpdateExpression="REMOVE claim_id, claim_until",
                ConditionExpression=Attr("claim_id").eq(lease),
            )
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            pass
        raise
    logger.info(
        "handin=%s assignment=%s outcome=%s latency_ms=%d", job.handin_id, job.assignment_id,
        verdict.completion.value, round((time.monotonic() - began) * 1000),
    )
    publish(tables, config, job.model_copy(update={"verdict": verdict}))


def handler(event: dict[str, Any], _context: object) -> None:
    try:
        parsed = _Event.model_validate(event)
    except ValidationError:
        return
    config, tables = load_config(), get_tables()
    rows = submissions(tables)
    for record in parsed.records:
        s3 = record.s3
        key = unquote_plus(s3.object.key)
        pieces = key.split("/")
        if s3.bucket.name != config.media_bucket or len(pieces) != 5 or pieces[0] != "handins":
            continue
        try:
            job = rows.get(pieces[3])
        except ValidationError:
            continue
        if job is not None and job.method is HandinMethod.photo and any(job.key(file) == key for file in job.files):
            _evaluate(tables, config, job)
