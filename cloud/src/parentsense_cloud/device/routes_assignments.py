"""Assignment details the compact Shadow cannot carry."""

from fastapi import HTTPException

from parentsense_cloud.common.ddb import get_tables
from parentsense_cloud.device.views import AssignmentBrief


def get_brief(thing: str, assignment_id: str) -> AssignmentBrief:
    tables = get_tables()
    device = tables.devices.get(thing)
    # Rows are keyed by thing, so another desk's assignment id is simply not found.
    assignment = tables.assignments.get(thing, assignment_id)
    if (
        device is None or device.household_id is None or device.pairing_pending
        or assignment is None or assignment.household_id != device.household_id
    ):
        raise HTTPException(404, "Unknown assignment")
    return AssignmentBrief(assignment_id=assignment_id, description=assignment.description)
