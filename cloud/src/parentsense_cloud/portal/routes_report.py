from fastapi import APIRouter

from parentsense_cloud.common.auth import AssignmentAccess, Database
from parentsense_cloud.common.config import load_config
from parentsense_cloud.portal.routes_evidence import photos
from parentsense_cloud.portal.views import Report, TimelineItem
from parentsense_cloud.report.invoke import retry_missing_report
from parentsense_contracts.ledger import WindowSummary

router = APIRouter()


@router.get("/v1/assignments/{assignmentId}/report", operation_id="getReport")
def get_report(assignmentId: str, assignment: AssignmentAccess, tables: Database) -> Report:
    windows = sorted(tables.windows.query(assignmentId), key=lambda window: window.attempt)
    attempt = max(assignment.attempt, windows[-1].attempt) if windows else assignment.attempt
    evidence = photos(assignment, tables, attempt=attempt)
    timeline = tables.timeline.query(f"{assignmentId}#{attempt}")
    timeline.extend(TimelineItem(
        ts=photo.at, kind="evidence", evidence_id=photo.evidence_id, text="Evidence photo saved",
    ) for photo in evidence)
    timeline.sort(key=lambda item: item.ts)
    handin_id = assignment.handin_id if assignment.attempt == attempt else None
    if handin_id is None and windows and windows[-1].attempt == attempt:
        handin_id = windows[-1].handin_id
    handin = tables.handins.get(handin_id) if handin_id is not None else None
    narrative = tables.reports.get(assignmentId, str(attempt))
    if narrative is None and windows and windows[-1].attempt == attempt:
        retry_missing_report(load_config(), tables, windows[-1])
    return Report(
        assignment=assignment.as_assignment(),
        windows=[
            WindowSummary.model_validate(window.model_dump(include=set(WindowSummary.model_fields)))
            for window in windows
        ],
        timeline=timeline,
        handin=handin.verdict if handin and handin.assignment_id == assignmentId else None,
        narrative=narrative,
        evidence=evidence,
    )
