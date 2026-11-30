from datetime import timedelta
from enum import StrEnum

from parentsense_cloud.common.ddb import DeviceRow
from parentsense_contracts.assignment import LATE_WINDOW, Assignment
from parentsense_contracts.mqtt import AssignmentMessage, Envelope, HealthMessage


class Rejection(StrEnum):
    unknown_device = "unknown_device"
    simulator = "simulator"
    self_time = "self_time"
    unknown_assignment = "unknown_assignment"
    outside_window = "outside_window"
    duplicate = "duplicate"


def accept(
    msg: Envelope, *, device: DeviceRow | None, assignment: Assignment | None, stage: str,
) -> Rejection | None:
    if device is None or device.thing_id != msg.thing_id:
        return Rejection.unknown_device
    if msg.source == "simulator" and stage != "dev":
        return Rejection.simulator
    if isinstance(msg, HealthMessage):
        return None
    if msg.assignment_id is None:
        return Rejection.self_time
    if (
        assignment is None or assignment.assignment_id != msg.assignment_id
        or assignment.thing_id != msg.thing_id or assignment.household_id != device.household_id
    ):
        return Rejection.unknown_assignment
    # Section 9.1 bounds sensor evidence. The desk can report lifecycle changes after the due time.
    if not isinstance(msg, AssignmentMessage):
        stop = assignment.due_by + (LATE_WINDOW if assignment.allow_late else timedelta())
        if not assignment.start_after - timedelta(minutes=10) <= msg.ts <= stop:
            return Rejection.outside_window
    return None
