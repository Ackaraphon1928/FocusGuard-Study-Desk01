"""Translate guardian commands into local desk actions."""
from collections.abc import Callable
from datetime import datetime

from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.cmd import AckStatus, Command

from ...models import RuntimeState
from ..activity.scheduler import CheckBusy, ChecksOff
from ..activity.service import ActivityService, CheckNotAllowed
from ..lifecycle import AssignmentManager
from .commands import CommandHandler


def nudge_handler(manager: AssignmentManager, emit: Callable[[str, datetime], None]) -> CommandHandler:
    def handle(command: Command, at: datetime) -> tuple[AckStatus, str | None]:
        assignment = manager.active()
        if assignment is None or assignment.state is not AssignmentState.ACTIVE:
            return AckStatus.not_in_assignment, None
        if command.message is None:
            return AckStatus.rejected, None
        emit(command.message, at)
        return AckStatus.done, None
    return handle


def capture_now_handler(manager: AssignmentManager, service: ActivityService,
                        state: Callable[[], RuntimeState]) -> CommandHandler:
    def handle(command: Command, at: datetime) -> tuple[AckStatus, str | None]:
        assignment = manager.active()
        if assignment is None or assignment.state is not AssignmentState.ACTIVE:
            return AckStatus.not_in_assignment, None
        open_id = service.open_check_id()
        if open_id is not None:
            return AckStatus.done, open_id
        try:
            check = service.request_now(at, state(), cmd_id=command.cmd_id)
        except CheckBusy:
            check_id = service.open_check_id()
            return (AckStatus.done, check_id) if check_id else (AckStatus.rejected, None)
        except (ChecksOff, CheckNotAllowed):
            return AckStatus.rejected, None
        return AckStatus.done, check.check_id
    return handle
