from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from parentsense_contracts.assignment import LATE_WINDOW, TERMINAL_STATES, Assignment
from parentsense_contracts.shadow import (
    MAX_SHADOW_ITEMS,
    AssignmentItem,
    AssignmentsDesired,
    Decision,
    assignments_shadow_fits,
)


def build_assignments_desired(
    items: Sequence[Assignment],
    decisions: Mapping[str, Decision],
    cancelled: Sequence[str],
    *,
    now: datetime,
    version: int,
) -> AssignmentsDesired:
    cancelled_ids = set(cancelled)
    upcoming = sorted(
        (
            item for item in items
            if item.state not in TERMINAL_STATES and item.assignment_id not in cancelled_ids
            and item.start_after <= now + timedelta(hours=24)
            and item.due_by + (LATE_WINDOW if item.allow_late else timedelta()) > now
        ),
        key=lambda item: (item.due_by, item.assignment_id),
    )[:MAX_SHADOW_ITEMS]
    compact = tuple(
        AssignmentItem.model_validate({
            **item.model_dump(include=set(AssignmentItem.model_fields) - {"id"}),
            "id": item.assignment_id,
        })
        for item in upcoming
    )
    while True:
        doc = AssignmentsDesired(version=version, items=compact, decisions=dict(decisions), cancelled=tuple(cancelled))
        if assignments_shadow_fits(doc):
            return doc
        if not compact:
            raise ValueError("Assignment changes exceed the Shadow size limit")
        compact = compact[:-1]
