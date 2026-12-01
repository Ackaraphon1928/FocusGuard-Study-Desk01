"""Send short-lived guardian commands and look up their acknowledgements."""
from datetime import UTC, datetime, timedelta
import logging
from uuid import uuid4

from boto3.dynamodb.conditions import Attr
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from parentsense_cloud.common.auth import CurrentUser, Database, DeviceAccess, require_device
from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import CommandRow, timestamp
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.handin.storage import iot_data
from parentsense_cloud.portal.views import CommandView, SendCommandRequest
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.cmd import Command, CommandKind
from parentsense_contracts.family import ReportPersona
from parentsense_contracts.mqtt import device_topic

router = APIRouter()
NUDGE_PRESETS: dict[ReportPersona, tuple[str, ...]] = {
    ReportPersona.supportive: ('Keep going, 10 more minutes!', 'Nice focus today.',
                               'Time for a short break?', 'Proud of you.'),
    ReportPersona.asian_parent: ('Your cousin is still studying.', 'Phone. Now. In the parking spot.',
                                 "Sit up straight. Doctors don't slouch.", 'Mom is watching. Lovingly.'),
}


def now() -> datetime:
    return datetime.now(UTC)


class _RateRow(BaseModel):
    times: list[int | dict[str, int | str]]
    revision: int


def _reserve(tables: Database, thing: str, kind: CommandKind, at: datetime, token: str) -> None:
    """Reserve a slot with optimistic locking, including concurrent Lambda invocations."""
    table = tables.commands.table
    key = {'pk': f'rate#{kind.value}#{thing}'}
    now_ms = int(at.timestamp() * 1000)
    threshold = now_ms - 3_600_000
    limit = 3 if kind is CommandKind.nudge else 6
    while True:
        previous = table.get_item(Key=key, ConsistentRead=True).get('Item')
        rate = _RateRow.model_validate(previous, strict=False) if previous else None
        times = [t for t in rate.times if (t if isinstance(t, int) else int(t['at'])) > threshold] if rate else []
        if len(times) >= limit:
            word = 'Nudge' if kind is CommandKind.nudge else 'Peek'
            raise HTTPException(429, f'{word} limit reached ({limit} per hour).')
        revision = rate.revision if rate else 0
        try:
            table.put_item(
                Item={**key, 'times': [*times, {'at': now_ms, 'token': token}], 'revision': revision + 1,
                      'expires_at': int(at.timestamp()) + 86400},
                ConditionExpression=Attr('revision').eq(revision) if previous else Attr('pk').not_exists(),
            )
            return
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            continue


def _release(tables: Database, thing: str, kind: CommandKind, token: str) -> None:
    table = tables.commands.table
    key = {'pk': f'rate#{kind.value}#{thing}'}
    while True:
        previous = table.get_item(Key=key, ConsistentRead=True).get('Item')
        if not previous:
            return
        rate = _RateRow.model_validate(previous, strict=False)
        times = [t for t in rate.times if isinstance(t, int) or t.get('token') != token]
        if len(times) == len(rate.times):
            return
        try:
            table.update_item(Key=key, UpdateExpression='SET #times = :times, revision = :next',
                              ExpressionAttributeNames={'#times': 'times'},
                              ExpressionAttributeValues={':times': times, ':next': rate.revision + 1},
                              ConditionExpression=Attr('revision').eq(rate.revision))
            return
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            continue


def _skip_rate_limit(kind: CommandKind, device: DeviceAccess) -> bool:
    return (
        kind is CommandKind.capture_now
        and device.family is not None
        and device.family.report_persona is ReportPersona.asian_parent
    )


@router.get('/v1/nudge-presets', operation_id='listNudgePresets')
def list_nudge_presets(persona: ReportPersona) -> list[str]:
    return list(NUDGE_PRESETS[persona])


@router.post('/v1/devices/{thingId}/cmd', operation_id='sendCommand')
def send_command(thingId: str, device: DeviceAccess, body: SendCommandRequest, tables: Database) -> CommandView:
    if body.kind not in (CommandKind.nudge, CommandKind.capture_now):
        raise HTTPException(422, 'Unsupported command.')
    if body.kind is CommandKind.nudge and (body.message is None or not body.message.strip()):
        raise HTTPException(422, 'A nudge needs a message.')
    if body.kind is CommandKind.capture_now and body.message is not None:
        raise HTTPException(422, 'A Peek does not accept a message.')
    active = [row for row in tables.assignments.query(thingId)
              if row.household_id == device.household_id and row.state is AssignmentState.ACTIVE and not row.cancel_requested]
    if not active:
        raise HTTPException(409, 'No assignment is running.')
    assignment = min(active, key=lambda row: (row.due_by, row.assignment_id))
    at = now()
    command = Command(cmd_id=str(uuid4()), kind=body.kind, issued_at=at,
                      expires_at=at + timedelta(seconds=30), message=body.message)
    rate_limited = not _skip_rate_limit(body.kind, device)
    if rate_limited:
        _reserve(tables, thingId, body.kind, at, command.cmd_id)
    try:
        row = CommandRow(cmd_id=command.cmd_id, kind=command.kind, status='sent', issued_at=at,
                         check_id=None, verdict=None, thing_id=thingId, household_id=device.household_id, expires_at=int(at.timestamp()) + 86400,
                         assignment_id=assignment.assignment_id, attempt=assignment.attempt, deadline_at=timestamp(command.expires_at))
        tables.commands.put(row, command.cmd_id)
        iot_data(load_config().iot_data_endpoint).publish(topic=device_topic(thingId, 'cmd'),
                                                           payload=command.model_dump_json().encode(), qos=1)
    except Exception:
        if rate_limited:
            try:
                _release(tables, thingId, body.kind, command.cmd_id)
            except Exception:
                logging.exception('Could not release failed command reservation')
        raise
    return CommandView.model_validate(row.model_dump())


@router.get('/v1/cmd/{cmdId}', operation_id='getCommand')
def get_command(cmdId: str, user: CurrentUser, tables: Database) -> CommandView:
    try:
        row = tables.commands.get(cmdId)
    except ValidationError:
        raise NotFoundError() from None
    if row is None:
        raise NotFoundError()
    device = require_device(row.thing_id, user, tables)
    if row.household_id != device.household_id:
        raise NotFoundError()
    status = row.status
    if status == 'sent' and now() >= row.issued_at + timedelta(seconds=30):
        status = 'device_offline'
    verdict = row.verdict
    if row.check_id is not None and row.assignment_id is not None and row.attempt is not None:
        timeline = tables.timeline.query(f'{row.assignment_id}#{row.attempt}')
        verdict = next((event.verdict for event in timeline if event.verdict is not None
                        and event.verdict.check_id == row.check_id), None)
    return CommandView(cmd_id=row.cmd_id, kind=row.kind, status=status, issued_at=row.issued_at,
                       check_id=row.check_id, verdict=verdict)
