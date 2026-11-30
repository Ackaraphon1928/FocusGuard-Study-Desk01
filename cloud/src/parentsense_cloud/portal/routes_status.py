from datetime import UTC, datetime, timedelta

from fastapi import APIRouter

from parentsense_cloud.common.auth import Database, DeviceAccess
from parentsense_cloud.common.ddb import AssignmentRow, attempt_key
from parentsense_cloud.portal.views import AssignmentSummary, DeviceStatus
from parentsense_contracts.assignment import AssignmentState

router = APIRouter()
RUNNING = frozenset({AssignmentState.ACTIVE, AssignmentState.PAUSED})


def _current(tables: Database, thing: str, household: str | None, now: datetime, online: bool) -> AssignmentSummary | None:
    rows = [
        row for row in tables.assignments.query(thing)
        if row.household_id == household
    ]
    running = [row for row in rows if row.state in RUNNING]
    row: AssignmentRow | None
    if running:
        row = min(running, key=lambda row: (row.due_by, row.assignment_id))
    elif not online:
        row = max(
            (
                row for row in rows
                if not row.cancel_requested and row.state == AssignmentState.SCHEDULED and row.due_by < now
            ),
            key=lambda row: (row.due_by, row.assignment_id),
            default=None,
        )
    else:
        row = None
    if row is None:
        return None

    provisional = not online and row.due_by < now
    timeline = tables.timeline.query(f"{row.assignment_id}#{row.attempt}")
    verdict = max((event for event in timeline if event.verdict is not None), key=lambda event: event.ts, default=None)
    window = tables.windows.get(row.assignment_id, attempt_key(row.attempt))
    started = row.started_at
    if started is None:
        starts = [event.ts for event in timeline if event.state == AssignmentState.ACTIVE]
        started = min(starts, default=window.started_at if window else None)
    return AssignmentSummary(
        assignment_id=row.assignment_id,
        title=row.title,
        kind=row.kind,
        state=AssignmentState.OVERDUE if provisional else row.state,
        attempt=row.attempt,
        started_at=started,
        totals=row.totals if row.totals is not None else (window.totals if window else None),
        current_label=verdict.verdict.label if verdict and verdict.verdict is not None else None,
        provisional=provisional,
    )


@router.get("/v1/devices/{thingId}/status", operation_id="getDeviceStatus")
def get_device_status(thingId: str, device: DeviceAccess, tables: Database) -> DeviceStatus:
    now = datetime.now(UTC)
    last_seen = device.last_seen
    online = (
        last_seen is not None
        and now - timedelta(seconds=120) <= last_seen <= now + timedelta(seconds=30)
    )
    return DeviceStatus(
        online=online, last_seen=last_seen, health=device.health, live=device.live,
        current=_current(tables, device.thing_id, device.household_id, now, online),
    )
