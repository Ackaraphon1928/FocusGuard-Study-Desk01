"""Scoped media keys and replayable hand-in results."""

from __future__ import annotations

import logging
from functools import lru_cache
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Protocol, cast

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.config import Config
from pydantic import AwareDatetime, BaseModel

from parentsense_cloud.common.config import CloudConfig
from parentsense_cloud.common.ddb import Repository, Tables, timestamp
from parentsense_cloud.device.views import HandinFile
from parentsense_cloud.portal.views import TimelineItem
from parentsense_cloud.common.ddb import attempt_key
from parentsense_cloud.report.invoke import invoke_report
from parentsense_contracts.assignment import AssignmentState, HandinMethod, WorkType
from parentsense_contracts.handin import HandinVerdict
from parentsense_contracts.mqtt import HandinResultMessage, device_topic

if TYPE_CHECKING:
    from mypy_boto3_iot_data.client import IoTDataPlaneClient

logging.getLogger("botocore").setLevel(logging.WARNING)
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MEDIA_URL_SECONDS = 600


class Submission(BaseModel):
    handin_id: str
    thing_id: str
    household_id: str
    assignment_id: str
    attempt: int
    due_by: AwareDatetime
    submitted_at: AwareDatetime
    title: str
    subject: str
    work_type: WorkType
    description: str | None = None
    redo_note: str | None = None
    method: HandinMethod
    files: list[HandinFile]
    note: str | None
    link: str | None
    event_id: str
    verdict: HandinVerdict | None = None

    def key(self, file: HandinFile) -> str:
        return f"handins/{self.household_id}/{self.assignment_id}/{self.handin_id}/{file.name}"


class MediaClient(Protocol):
    def get_object(self, **kwargs: Any) -> dict[str, Any]: ...
    def head_object(self, **kwargs: Any) -> dict[str, Any]: ...
    def delete_object(self, **kwargs: Any) -> dict[str, Any]: ...
    def generate_presigned_url(self, ClientMethod: str, **kwargs: Any) -> str: ...


@lru_cache(maxsize=1)
def media() -> MediaClient:
    return cast(MediaClient, boto3.client("s3", config=Config(signature_version="s3v4")))


@lru_cache(maxsize=2)
def iot_data(endpoint: str) -> IoTDataPlaneClient:
    if endpoint and "://" not in endpoint:
        endpoint = f"https://{endpoint}"
    return cast("IoTDataPlaneClient", boto3.client("iot-data", endpoint_url=endpoint or None))


def submissions(tables: Tables) -> Repository[Submission]:
    return Repository(tables.handins.table, Submission)


def photo_batch_id(thing: str, assignment: str, attempt: int, names: list[str]) -> str:
    # The edge uses the local draft UUID in every page name and retries with the same names.
    return sha256("\0".join((thing, assignment, str(attempt), *names)).encode()).hexdigest()


def attempt_handin(tables: Tables, assignment_id: str, attempt: int) -> str | None:
    """Find the published hand-in for an attempt, including pre-index records."""
    key = f"attempt#{assignment_id}#{attempt}"
    item = tables.handins.table.get_item(Key={"pk": key}, ConsistentRead=True).get("Item")
    if item is not None:
        return str(item["handin_id"])
    # Older submissions predate the per-attempt lookup. The existing index is
    # eventually consistent, but preserves the attempt and submission time.
    rows = tables.handins.rows(assignment_id, index="by_assignment", partition="assignment_id")
    candidates = [row for row in rows if row.get("attempt") == attempt and row.get("verdict") is not None
                  and isinstance(row.get("handin_id"), str) and isinstance(row.get("submitted_at"), str)]
    if not candidates:
        return None
    return str(max(candidates, key=lambda row: str(row["submitted_at"]))["handin_id"])


def redo_note(tables: Tables, assignment_id: str, attempt: int) -> str | None:
    """The guardian's note on the previous attempt's decision, for a redo."""
    if attempt < 2:
        return None
    previous = attempt_handin(tables, assignment_id, attempt - 1)
    if previous is None:
        return None
    item = tables.handins.table.get_item(Key={"pk": previous}, ConsistentRead=True).get("Item")
    decision = item.get("decision") if item is not None else None
    note = decision.get("note") if isinstance(decision, dict) else None
    return note.strip() or None if isinstance(note, str) else None


def publish(tables: Tables, config: CloudConfig, submission: Submission) -> None:
    verdict = submission.verdict
    assert verdict is not None
    # Keep this separate from window summaries, which can be replaced by later
    # edge messages that do not contain a hand-in ID.
    try:
        tables.handins.table.put_item(
            Item={"pk": f"attempt#{submission.assignment_id}#{submission.attempt}",
                  "handin_id": submission.handin_id, "submitted_at": timestamp(submission.submitted_at)},
            ConditionExpression=Attr("submitted_at").not_exists() | Attr("submitted_at").lte(timestamp(submission.submitted_at)),
        )
    except tables.handins.table.meta.client.exceptions.ConditionalCheckFailedException:
        pass
    message = HandinResultMessage(
        event_id=submission.event_id, thing_id=submission.thing_id, ts=submission.submitted_at,
        source="hardware", clock_synced=True, assignment_id=submission.assignment_id,
        attempt=submission.attempt, verdict=verdict,
    )
    at = timestamp(submission.submitted_at)
    item = TimelineItem(
        ts=submission.submitted_at, kind="verdict",
        text="Homework marked as done" if verdict.method is HandinMethod.mark_done else "Hand-in photo checked",
    )
    tables.timeline.put(item, f"{submission.assignment_id}#{submission.attempt}", f"{at}#{submission.event_id}")
    assignments = tables.assignments.table
    try:
        assignments.update_item(
            Key={"pk": submission.thing_id, "sk": submission.assignment_id},
            UpdateExpression="SET handin_id = :id",
            ExpressionAttributeValues={":id": submission.handin_id},
            ConditionExpression=(
                Attr("state").eq(AssignmentState.HANDIN_PENDING.value)
                & Attr("redo_count").eq(submission.attempt - 1)
                & (Attr("event_ts").not_exists() | Attr("event_ts").eq(None) | Attr("event_ts").lte(at))
            ),
        )
    except assignments.meta.client.exceptions.ConditionalCheckFailedException:
        pass
    if tables.windows.get(submission.assignment_id, attempt_key(submission.attempt)) is not None:
        invoke_report(config, submission.assignment_id, submission.attempt)
    iot_data(config.iot_data_endpoint).publish(
        topic=device_topic(submission.thing_id, "handin/result"),
        payload=message.model_dump_json().encode(),
        qos=1,
    )
