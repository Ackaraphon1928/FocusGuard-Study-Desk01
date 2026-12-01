from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from boto3.dynamodb.conditions import Attr, ConditionBase

from parentsense_cloud.common.config import CloudConfig, load_config
from parentsense_cloud.common.ddb import (
    AssignmentRow,
    DedupeRow,
    DeviceRow,
    Tables,
    WindowRow,
    attempt_key,
    model_item,
    timestamp,
)
from parentsense_cloud.report.invoke import invoke_report
from parentsense_cloud.ingest.influx import line_for, write_line
from parentsense_cloud.ingest.rules import Rejection, accept
from parentsense_cloud.portal.views import TimelineItem
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.cmd import CommandAck
from parentsense_contracts.mqtt import (
    ActivityMessage,
    AssignmentMessage,
    ChairMessage,
    EnvironmentMessage,
    Envelope,
    HealthMessage,
    PostureMessage,
    SessionMessage,
)

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.type_defs import TableAttributeValueTypeDef

logger = logging.getLogger(__name__)
MESSAGE_TYPES: dict[str, type[Envelope]] = {
    "activity": ActivityMessage,
    "assignment": AssignmentMessage,
    "chair": ChairMessage,
    "environment": EnvironmentMessage,
    "health": HealthMessage,
    "posture": PostureMessage,
    "session": SessionMessage,
}


def handler(event: dict[str, object], context: object) -> None:
    try:
        _ingest(event)
    except Exception as exc:
        # SDK and validation exceptions may include records or response bodies.
        raise RuntimeError(f"Ingest failed ({type(exc).__name__})") from None


def _ingest(event: dict[str, object]) -> None:
    thing = event.get("thing_id")
    topic = event.get("topic_name")
    if not isinstance(thing, str) or not re.fullmatch(r"[a-zA-Z0-9:_-]{1,128}", thing):
        logger.info("ingest rejected: invalid thing id")
        return
    if not isinstance(topic, str) or (topic not in MESSAGE_TYPES and topic != "cmd/ack"):
        logger.info("ingest rejected: invalid topic; thing=%s", thing)
        return
    body = {key: value for key, value in event.items() if key != "topic_name"}
    try:
        if topic == "cmd/ack":
            del body["thing_id"]
            ack = CommandAck.model_validate_json(json.dumps(body))
            msg = None
        else:
            ack = None
            msg = MESSAGE_TYPES[topic].model_validate_json(json.dumps(body, allow_nan=False))
    except (ValueError, TypeError):
        logger.info("ingest rejected: invalid message; thing=%s topic=%s", thing, topic)
        return

    config = load_config()
    tables = Tables(config)
    device = tables.devices.get(thing)
    assignment = None
    if msg is not None and msg.assignment_id is not None and device is not None:
        assignment = tables.assignments.get(thing, msg.assignment_id)
    if msg is None:
        rejection = Rejection.unknown_device if device is None else None
    else:
        assignment_for_window = assignment
        if (
            assignment is not None and assignment.redo_due_by is not None
            and msg.attempt == assignment.attempt + 1
        ):
            assignment_for_window = assignment.model_copy(update={"due_by": assignment.redo_due_by})
        rejection = accept(msg, device=device, assignment=assignment_for_window, stage=config.stage)
        if isinstance(msg, AssignmentMessage) and msg.summary is not None and (
            msg.summary.assignment_id != msg.assignment_id or msg.summary.attempt != msg.attempt
        ):
            logger.info("ingest rejected: inconsistent summary; thing=%s event=%s", thing, msg.event_id)
            return
    if rejection is not None or device is None:
        logger.info("ingest rejected: %s; thing=%s topic=%s", rejection, thing, topic)
        return

    if msg is not None:
        event_id = msg.event_id
    else:
        assert ack is not None
        # CommandAck predates the telemetry envelope and carries no event_id.
        digest = hashlib.sha256(f"{thing}\n{ack.model_dump_json()}".encode()).hexdigest()
        event_id = f"ack:{digest}"
    if not _consume(tables, config, device, topic, event_id, msg, ack):
        logger.info("ingest rejected: %s; thing=%s topic=%s event=%s", Rejection.duplicate, thing, topic, event_id)
    else:
        logger.info("ingest accepted; thing=%s topic=%s event=%s", thing, topic, event_id)


def _consume(
    tables: Tables, config: CloudConfig, device: DeviceRow, topic: str, event_id: str,
    msg: Envelope | None, ack: CommandAck | None,
) -> bool:
    now = int(datetime.now(UTC).timestamp())
    claim_id = str(uuid4())
    dedupe = tables.ingest_dedupe
    claim = DedupeRow(expires_at=now + 7 * 86400, claim_id=claim_id, lease_until=now + 60)
    if not dedupe.put(
        claim, event_id, condition=(
            Attr("pk").not_exists() | Attr("expires_at").lte(now) | Attr("lease_until").lte(now)
        ),
    ):
        return False
    owns_claim = Attr("claim_id").eq(claim_id)
    try:
        if msg is not None:
            _apply_message(tables, config, device, topic, msg)
        elif ack is not None:
            _apply_ack(tables, device.thing_id, ack)
        dedupe.put(DedupeRow(expires_at=claim.expires_at), event_id, condition=owns_claim)
    except Exception:
        try:
            dedupe.table.delete_item(Key={"pk": event_id}, ConditionExpression=owns_claim)
        except dedupe.table.meta.client.exceptions.ConditionalCheckFailedException:
            pass
        logger.warning("ingest write failed; thing=%s topic=%s event=%s", device.thing_id, topic, event_id)
        raise
    return True


def _older(field: str, value: str) -> ConditionBase:
    attr = Attr(field)
    return attr.not_exists() | attr.eq(None) | attr.lt(value)


def _apply_message(tables: Tables, config: CloudConfig, device: DeviceRow, topic: str, msg: Envelope) -> None:
    if isinstance(msg, HealthMessage):
        table = tables.devices.table
        ts = timestamp(msg.ts)
        try:
            table.update_item(
                Key={"pk": msg.thing_id},
                UpdateExpression="SET last_seen = :ts, health = :health",
                ExpressionAttributeValues={":ts": ts, ":health": model_item(msg)},
                ConditionExpression=Attr("pk").exists() & _older("last_seen", ts),
            )
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            pass
        return
    if isinstance(msg, SessionMessage):
        return
    assert msg.assignment_id is not None and msg.attempt is not None
    partition = f"{msg.assignment_id}#{msg.attempt}"
    order = f"{timestamp(msg.ts)}#{msg.event_id}"
    if isinstance(msg, (ChairMessage, EnvironmentMessage, PostureMessage)):
        _update_live(tables, device, topic, msg)
        if isinstance(msg, ChairMessage) and msg.episode_duration_ms is not None:
            tables.timeline.put(TimelineItem(ts=msg.ts, kind="episode", text="Chair movement"), partition, order)
        write_line(config, line_for(topic, msg))
    elif isinstance(msg, ActivityMessage):
        tables.timeline.put(TimelineItem(
            ts=msg.ts, kind="verdict", verdict=msg.verdict,
            text=msg.verdict.label.value.replace("_", " ").capitalize(),
        ), partition, order)
        if tables.windows.get(msg.assignment_id, attempt_key(msg.attempt)) is not None:
            invoke_report(config, msg.assignment_id, msg.attempt)
    elif isinstance(msg, AssignmentMessage):
        _update_assignment(tables, msg, msg.assignment_id, msg.attempt, order)
        if msg.summary is not None:
            row = WindowRow.model_validate({
                **msg.summary.model_dump(), "event_ts": msg.ts, "event_order": order,
            })
            tables.windows.put(
                row, msg.assignment_id, attempt_key(msg.attempt), condition=_older("event_order", order),
            )
        tables.timeline.put(TimelineItem(
            ts=msg.at, kind="transition", state=msg.state, text=msg.state.value.replace("_", " ").capitalize(),
        ), partition, order)
        if msg.summary is not None:
            invoke_report(config, msg.assignment_id, msg.attempt)


def _update_live(
    tables: Tables, device: DeviceRow, topic: str, msg: ChairMessage | EnvironmentMessage | PostureMessage,
) -> None:
    table = tables.devices.table
    while True:
        previous = (
            device.live.chair if isinstance(msg, ChairMessage) else
            device.live.environment if isinstance(msg, EnvironmentMessage) else
            device.live.posture
        )
        if previous is not None and (previous.ts, previous.event_id) >= (msg.ts, msg.event_id):
            return
        revision = Attr("live_revision")
        condition = revision.eq(device.live_revision)
        if device.live_revision is None:
            condition = condition | revision.not_exists()
        live = model_item(device.live)
        live[topic] = model_item(msg)
        try:
            table.update_item(
                Key={"pk": device.thing_id},
                UpdateExpression="SET #live = :live, live_revision = :revision",
                ExpressionAttributeNames={"#live": "live"},
                ExpressionAttributeValues={":live": live, ":revision": (device.live_revision or 0) + 1},
                ConditionExpression=Attr("pk").exists() & condition,
            )
            return
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            refreshed = tables.devices.get(device.thing_id)
            if refreshed is None:
                return
            device = refreshed


def _update_assignment(
    tables: Tables, msg: AssignmentMessage, assignment_id: str, attempt: int, order: str,
) -> None:
    table = tables.assignments.table
    current = tables.assignments.get(msg.thing_id, assignment_id)
    while current is not None:
        if current.attempt > attempt or (current.attempt == attempt and (current.event_order or "") >= order):
            return
        fields = _assignment_fields(current, msg, attempt, order)
        names = {f"#field{index}": name for index, name in enumerate(fields)}
        values = {f":field{index}": value for index, value in enumerate(fields.values())}
        updates = ", ".join(f"#field{index} = :field{index}" for index in range(len(fields)))
        expected = Attr("event_order").eq(current.event_order)
        if current.event_order is None:
            expected = expected | Attr("event_order").not_exists()
        try:
            table.update_item(
                Key={"pk": msg.thing_id, "sk": assignment_id},
                UpdateExpression=f"SET {updates}",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ConditionExpression=Attr("pk").exists() & expected,
            )
            return
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            current = tables.assignments.get(msg.thing_id, assignment_id)


def _assignment_fields(
    current: AssignmentRow, msg: AssignmentMessage, attempt: int, order: str,
) -> dict[str, TableAttributeValueTypeDef]:
    fields: dict[str, TableAttributeValueTypeDef] = {
        "state": msg.state.value, "event_ts": timestamp(msg.ts), "redo_count": attempt - 1, "event_order": order,
    }
    next_attempt = current.attempt < attempt
    if next_attempt:
        fields.update(started_at=None, totals=None, handin_id=None)
        if current.redo_due_by is not None:
            fields.update(due_by=timestamp(current.redo_due_by), redo_due_by=None)
    if msg.summary is not None:
        fields["started_at"] = timestamp(msg.summary.started_at)
    elif msg.state == AssignmentState.ACTIVE and (next_attempt or current.started_at is None):
        fields["started_at"] = timestamp(msg.at)
    totals = msg.summary.totals if msg.summary is not None else msg.totals
    if totals is not None:
        fields["totals"] = model_item(totals)
    handin_id = msg.handin_id or (msg.summary.handin_id if msg.summary is not None else None)
    if handin_id is not None:
        fields["handin_id"] = handin_id
    return fields


def _apply_ack(tables: Tables, thing: str, ack: CommandAck) -> None:
    table = tables.commands.table
    at = timestamp(ack.at)
    try:
        table.update_item(
            Key={"pk": ack.cmd_id},
            UpdateExpression="SET #status = :status, check_id = :check, ack_at = :at",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={":status": ack.status.value, ":check": ack.check_id, ":at": at},
            ConditionExpression=(Attr("thing_id").eq(thing) & _older("ack_at", at)
                                 & (Attr("deadline_at").not_exists() | Attr("deadline_at").eq(None)
                                    | (Attr("deadline_at").gte(timestamp(datetime.now(UTC)))
                                       & Attr("deadline_at").gte(at)))),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        pass
