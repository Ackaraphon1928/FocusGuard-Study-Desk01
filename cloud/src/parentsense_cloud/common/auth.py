from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request

from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import AssignmentRow, DeviceRow, Tables, get_tables
from parentsense_cloud.common.errors import NotFoundError
from parentsense_cloud.portal.views import Household


def current_user(request: Request) -> str:
    claim: object = request.scope.get("aws.event")
    for key in ("requestContext", "authorizer", "jwt", "claims", "sub"):
        if not isinstance(claim, dict):
            claim = None
            break
        claim = cast(dict[str, object], claim).get(key)
    if isinstance(claim, str) and claim:
        return claim
    if load_config().stage == "test":
        user = request.headers.get("X-Test-User")
        if user:
            return user
    raise HTTPException(401, "Sign in required")


CurrentUser = Annotated[str, Depends(current_user)]
Database = Annotated[Tables, Depends(get_tables)]


def require_household(householdId: str, user: CurrentUser, tables: Database) -> Household:
    if not tables.memberships.get(user, householdId):
        raise NotFoundError()
    household = tables.households.get(householdId)
    if household is None:
        raise NotFoundError()
    return household


def require_device(thingId: str, user: CurrentUser, tables: Database) -> DeviceRow:
    device = tables.devices.get(thingId)
    if device is None or device.household_id is None or device.pairing_pending:
        raise NotFoundError()
    require_household(device.household_id, user, tables)
    return device


def require_assignment(assignmentId: str, user: CurrentUser, tables: Database) -> AssignmentRow:
    assignment = tables.assignment_by_id(assignmentId)
    if assignment is None:
        raise NotFoundError()
    device = require_device(assignment.thing_id, user, tables)
    if device.household_id != assignment.household_id:
        raise NotFoundError()
    return assignment


HouseholdAccess = Annotated[Household, Depends(require_household)]
DeviceAccess = Annotated[DeviceRow, Depends(require_device)]
AssignmentAccess = Annotated[AssignmentRow, Depends(require_assignment)]
