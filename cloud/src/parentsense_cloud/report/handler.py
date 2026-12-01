"""Generate one assignment-attempt report from persisted observations."""
from datetime import UTC, datetime

from boto3.dynamodb.conditions import Attr

from parentsense_cloud.common.config import load_config
from parentsense_cloud.common.ddb import attempt_key, get_tables
from parentsense_cloud.handin.storage import attempt_handin
from parentsense_cloud.report.narrative import NarrativeContext, build_narrative
from parentsense_cloud.report.numbers import report_numbers
from parentsense_contracts.family import ReportPersona


def handler(event: dict[str, object], context: object) -> None:
    assignment_id = event.get('assignment_id')
    attempt = event.get('attempt')
    if not isinstance(assignment_id, str) or not assignment_id or type(attempt) is not int or attempt < 1:
        raise ValueError('invalid report request')
    started = datetime.now(UTC)
    tables = get_tables()
    assignment = tables.assignment_by_id(assignment_id)
    window = tables.windows.get(assignment_id, attempt_key(attempt))
    if assignment is None or window is None:
        # A newly created assignment may not yet be visible through the index.
        # Fail the asynchronous invocation so Lambda can retry it.
        raise LookupError('report source is not available')
    device = tables.devices.get(assignment.thing_id)
    if device is None or device.household_id != assignment.household_id:
        raise LookupError('assignment device is not available')
    # Some verdicts arrive after the window summary. The assignment row carries
    # the current attempt's hand-in until the desk replays an updated summary.
    handin_id = window.handin_id
    if handin_id is None and assignment.attempt == attempt:
        handin_id = assignment.handin_id
    if handin_id is None:
        handin_id = attempt_handin(tables, assignment_id, attempt)
    if handin_id is not None and window.handin_id is None:
        window = window.model_copy(update={'handin_id': handin_id})
    handin = tables.handins.get(handin_id) if handin_id else None
    if handin is not None and handin.assignment_id != assignment_id:
        raise ValueError('hand-in belongs to another assignment')
    verdict = handin.verdict if handin else None
    family = device.family
    ctx = NarrativeContext(
        title=assignment.title, subject=assignment.subject,
        persona=family.report_persona if family else ReportPersona.supportive,
        household_id=assignment.household_id, assignment_id=assignment_id,
        cousin_name=family.cousin_name if family else None,
        material=verdict.material if verdict else None, kind=assignment.kind,
    )
    timeline = tables.timeline.query(f'{assignment_id}#{attempt}')
    numbers = report_numbers(window, timeline, verdict, assignment.as_assignment())
    result = build_narrative(numbers, ctx, load_config(), now=started)
    # An older, slower invocation must not overwrite a more recent regeneration.
    generated = result.model_dump(mode="json")["generated_at"]
    tables.reports.put(result, assignment_id, str(attempt), condition=(
        Attr("generated_at").not_exists() | Attr("generated_at").lt(generated)
    ))
