from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

from boto3.dynamodb.conditions import Attr
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import AwareDatetime, ValidationError

from parentsense_cloud.common.auth import AssignmentAccess, CurrentUser, Database, DeviceAccess, require_assignment, require_device
from parentsense_cloud.common.ddb import AssignmentRow, attempt_key, model_item, timestamp
from parentsense_cloud.common.config import load_config
from parentsense_cloud.report.invoke import invoke_report
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.common.iot import ShadowConflict, ShadowStore
from parentsense_cloud.common.shadow_builder import build_assignments_desired
from parentsense_cloud.portal.views import AssignmentListItem, CreateAssignmentRequest, HandinDecisionRequest, UpdateAssignmentRequest
from parentsense_contracts.assignment import AssignmentState, can_transition
from parentsense_contracts.shadow import Decision

router = APIRouter()


def _view(row: AssignmentRow, reported_version: int) -> AssignmentListItem:
    synced = row.included_version is not None and reported_version >= row.included_version
    return AssignmentListItem(
        **row.as_assignment().model_dump(), sync="synced" if synced else "waiting_for_desk",
    )


def _validate_schedule(row: AssignmentRow, now: datetime) -> None:
    if row.due_by <= now:
        raise HTTPException(422, "This due time has already passed.")
    if row.due_by - row.start_after < timedelta(minutes=row.expected_minutes):
        raise HTTPException(422, "Expected minutes must fit in the assignment window.")


def _publish(
    thing: str, tables: Database, shadows: ShadowStore, *,
    cancel: str | None = None, review: tuple[str, Decision] | None = None,
) -> int:
    for _ in range(3):
        old, reported = shadows.get_assignments(thing)
        version = old.version if old else 0
        acknowledged = reported.version if reported else -1
        pending = old is not None and acknowledged < old.version
        decisions = dict(old.decisions) if old and pending else {}
        cancelled = list(old.cancelled) if old and pending else []
        if review is not None:
            decisions[review[0]] = review[1]
        if cancel is not None and cancel not in cancelled:
            cancelled.append(cancel)
        rows = tables.assignments.query(thing)
        try:
            doc = build_assignments_desired(
                [row for row in rows if not row.cancel_requested],
                decisions, cancelled, now=datetime.now(UTC), version=version + 1,
            )
        except ValueError:
            raise HTTPException(409, "There are too many pending desk changes.") from None
        try:
            shadows.put_assignments_desired(thing, doc)
        except ShadowConflict:
            continue

        published = {item.id for item in doc.items}
        table = tables.assignments.table
        for row in rows:
            if row.assignment_id not in published or row.included_version is not None:
                continue
            revision = Attr("edit_version")
            condition = revision.eq(row.edit_version)
            if row.edit_version is None:
                condition = condition | revision.not_exists()
            stored_version = Attr("included_version")
            try:
                table.update_item(
                    Key={"pk": thing, "sk": row.assignment_id},
                    UpdateExpression="SET included_version = :version",
                    ExpressionAttributeValues={":version": doc.version},
                    ConditionExpression=condition & (stored_version.not_exists() | stored_version.eq(None)),
                )
            except table.meta.client.exceptions.ConditionalCheckFailedException:
                continue
        return acknowledged
    raise HTTPException(409, "The desk assignments changed. Try again.")


@router.get("/v1/assignments", operation_id="listAssignments")
def list_assignments(
    thingId: str,
    device: DeviceAccess,
    tables: Database,
    shadows: ShadowStore,
    state: AssignmentState | None = None,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
) -> list[AssignmentListItem]:
    _, reported = shadows.get_assignments(device.thing_id)
    version = reported.version if reported is not None else -1
    rows = tables.assignments.query(device.thing_id)
    return [
        _view(row, version).model_copy(update={"seen_at": reported.seen.get(row.assignment_id, row.seen_at)})
        if reported is not None else _view(row, version)
        for row in sorted(rows, key=lambda row: (row.start_after, row.assignment_id))
        if (state is None or row.state == state)
        and (from_ is None or row.due_by >= from_)
        and (to is None or row.start_after <= to)
    ]


@router.post("/v1/assignments", operation_id="createAssignment")
def create_assignment(
    body: CreateAssignmentRequest, user: CurrentUser, tables: Database, shadows: ShadowStore,
) -> AssignmentListItem:
    device = require_device(body.thing_id, user, tables)
    if device.household_id is None or device.student_id is None:
        raise NotFoundError()
    try:
        row = AssignmentRow.model_validate({
            **body.model_dump(),
            "household_id": device.household_id,
            "student_id": device.student_id,
            "assignment_id": str(uuid4()),
            "created_by": f"guardian:{user}",
            "start_after": body.start_after.astimezone(UTC),
            "due_by": body.due_by.astimezone(UTC),
            "edit_version": 0,
        })
    except ValidationError:
        raise HTTPException(422, "Check the assignment window and hand-in methods.") from None
    _validate_schedule(row, datetime.now(UTC))
    tables.assignments.put(row, device.thing_id, row.assignment_id)
    acknowledged = _publish(device.thing_id, tables, shadows)
    return _view(tables.assignments.get(device.thing_id, row.assignment_id) or row, acknowledged)


@router.patch("/v1/assignments/{assignmentId}", operation_id="updateAssignment")
def update_assignment(
    assignmentId: str, assignment: AssignmentAccess, body: UpdateAssignmentRequest,
    tables: Database, shadows: ShadowStore,
) -> AssignmentListItem:
    state = assignment.state
    if assignment.cancel_requested or state not in (
        AssignmentState.SCHEDULED, AssignmentState.ACTIVE, AssignmentState.PAUSED,
    ):
        raise HTTPException(409, "This assignment can no longer be edited.")
    if state != AssignmentState.SCHEDULED and "start_after" in body.model_fields_set:
        if body.start_after != assignment.start_after:
            raise HTTPException(409, "The assignment has already started.")
    if state != AssignmentState.SCHEDULED and "description" in body.model_fields_set:
        if ((body.description or "").strip() or None) != assignment.description:
            raise HTTPException(409, "The assignment has already started.")
    changes = body.model_dump(exclude_unset=True)
    for field in ("start_after", "due_by"):
        value = changes.get(field)
        if isinstance(value, datetime):
            changes[field] = value.astimezone(UTC)
    try:
        updated = AssignmentRow.model_validate({
            **assignment.model_dump(), **changes,
            "included_version": None, "edit_version": (assignment.edit_version or 0) + 1,
        })
    except ValidationError:
        raise HTTPException(422, "Check the assignment window and hand-in methods.") from None
    if {"start_after", "due_by", "expected_minutes"} & changes.keys():
        _validate_schedule(updated, datetime.now(UTC))

    expected_revision = Attr("edit_version")
    condition = expected_revision.eq(assignment.edit_version)
    if assignment.edit_version is None:
        condition = condition | expected_revision.not_exists()
    event = Attr("event_ts")
    if assignment.event_ts is not None:
        condition = condition & event.eq(timestamp(assignment.event_ts))
    else:
        condition = condition & (event.not_exists() | event.eq(None))
    table = tables.assignments.table
    fields = (*changes, "included_version", "edit_version")
    data = model_item(updated)
    names = {f"#f{i}": name for i, name in enumerate(fields)}
    values = {f":update_{i}": data[name] for i, name in enumerate(fields)}
    assignments = ", ".join(f"#f{i} = :update_{i}" for i in range(len(fields)))
    try:
        table.update_item(
            Key={"pk": assignment.thing_id, "sk": assignmentId},
            UpdateExpression=f"SET {assignments}",
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            ConditionExpression=condition & Attr("state").eq(state.value),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise HTTPException(409, "The assignment changed. Reload and try again.") from None
    acknowledged = _publish(assignment.thing_id, tables, shadows)
    return _view(tables.assignments.get(assignment.thing_id, assignmentId) or updated, acknowledged)


@router.delete("/v1/assignments/{assignmentId}", operation_id="cancelAssignment", status_code=204)
def cancel_assignment(
    assignmentId: str, assignment: AssignmentAccess, tables: Database, shadows: ShadowStore,
) -> Response:
    if not can_transition(assignment.state, AssignmentState.CANCELLED):
        raise HTTPException(409, "This assignment can no longer be cancelled.")
    table = tables.assignments.table
    try:
        table.update_item(
            Key={"pk": assignment.thing_id, "sk": assignmentId},
            UpdateExpression="SET cancel_requested = :cancelled",
            ExpressionAttributeValues={":cancelled": True},
            ConditionExpression=Attr("pk").exists() & Attr("state").eq(assignment.state.value),
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise HTTPException(409, "The assignment changed. Reload and try again.") from None
    _publish(assignment.thing_id, tables, shadows, cancel=assignmentId)
    return Response(status_code=204)


@router.post("/v1/handins/{handinId}/decision", operation_id="decideHandin", status_code=204)
def decide_handin(
    handinId: str, body: HandinDecisionRequest, user: CurrentUser, tables: Database, shadows: ShadowStore,
) -> Response:
    handin = tables.handins.get(handinId)
    if handin is None:
        raise NotFoundError()
    assignment = require_assignment(handin.assignment_id, user, tables)
    try:
        decision = Decision.model_validate(body.model_dump())
    except ValidationError:
        raise HTTPException(422, "Provide a new due time for Redo.") from None
    if assignment.state != AssignmentState.SUBMITTED:
        raise HTTPException(409, "Only a submitted assignment can be reviewed.")
    if assignment.handin_id is not None and assignment.handin_id != handinId:
        raise NotFoundError()
    if decision.due_by is not None:
        if decision.due_by <= max(assignment.start_after, datetime.now(UTC)):
            raise HTTPException(422, "Choose a future due time after the start.")
        table = tables.assignments.table
        try:
            table.update_item(
                Key={"pk": assignment.thing_id, "sk": assignment.assignment_id},
                UpdateExpression="SET redo_due_by = :due",
                ExpressionAttributeValues={":due": timestamp(decision.due_by)},
                ConditionExpression=Attr("state").eq(AssignmentState.SUBMITTED.value),
            )
        except table.meta.client.exceptions.ConditionalCheckFailedException:
            raise HTTPException(409, "The assignment changed. Reload and try again.") from None
    _publish(assignment.thing_id, tables, shadows, review=(assignment.assignment_id, decision))
    tables.handins.table.update_item(
        Key={"pk": handinId},
        UpdateExpression="SET decision = :decision",
        ExpressionAttributeValues={":decision": model_item(decision)},
        ConditionExpression=Attr("pk").exists(),
    )
    if tables.windows.get(assignment.assignment_id, attempt_key(assignment.attempt)) is not None:
        invoke_report(load_config(), assignment.assignment_id, assignment.attempt)
    return Response(status_code=204)
