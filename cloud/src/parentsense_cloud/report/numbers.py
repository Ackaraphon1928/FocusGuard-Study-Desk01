"""Compute report facts from one attempt's stored evidence, without model input."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields

from parentsense_cloud.portal.views import TimelineItem
from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.assignment import Assignment, AssignmentKind, AssignmentState
from parentsense_contracts.handin import Completion, HandinVerdict
from parentsense_contracts.ledger import LedgerCategory, WindowSummary


@dataclass(frozen=True)
class ReportNumbers:
    on_task_min: int
    screen_min: int
    off_task_min: int
    break_min: int
    unverified_min: int
    paused_min: int
    offline_min: int
    phone_parked_min: int
    elapsed_min: int
    expected_min: int
    off_task_episodes: int
    phone_episodes: int
    head_down_episodes: int
    temperature_c_avg: float | None
    noise_dbfs_avg: float | None
    posture_good_pct: int | None
    completion: Completion | None
    handin_confidence: float | None
    late: bool | None
    finished_early: bool


def report_numbers(window: WindowSummary, timeline: Sequence[TimelineItem], handin: HandinVerdict | None,
                   assignment: Assignment) -> ReportNumbers:
    """Summarize one assignment attempt; repeated confirmation verdicts form one episode."""
    if window.assignment_id != assignment.assignment_id:
        raise ValueError('window and assignment do not match')
    if handin is not None and window.handin_id != handin.handin_id:
        raise ValueError('hand-in and window do not match')
    seconds = window.totals.seconds
    episodes: dict[ActivityLabel, int] = {ActivityLabel.PHONE_IN_USE: 0, ActivityLabel.HEAD_DOWN: 0,
                                          ActivityLabel.OTHER: 0}
    previous: ActivityLabel | None = None
    seen: set[str] = set()
    for item in sorted(timeline, key=lambda entry: entry.ts):
        verdict = item.verdict if item.kind == 'verdict' else None
        if verdict is None or verdict.check_id in seen:
            continue
        seen.add(verdict.check_id)
        label = verdict.label
        if label in episodes and label != previous:
            episodes[label] += 1
        previous = label
    # Paused and offline time does not count toward the desk's expected work duration.
    elapsed = sum(value for category, value in seconds.items()
                  if category not in (LedgerCategory.paused, LedgerCategory.offline))
    conditions = window.conditions
    return ReportNumbers(
        on_task_min=round(seconds[LedgerCategory.on_task] / 60),
        screen_min=round(seconds[LedgerCategory.screen] / 60),
        off_task_min=round(seconds[LedgerCategory.off_task] / 60),
        break_min=round(seconds[LedgerCategory.break_] / 60),
        unverified_min=round(seconds[LedgerCategory.unverified] / 60),
        paused_min=round(seconds[LedgerCategory.paused] / 60),
        offline_min=round(seconds[LedgerCategory.offline] / 60),
        phone_parked_min=round(window.phone_parked_seconds / 60), elapsed_min=round(elapsed / 60),
        expected_min=assignment.expected_minutes, off_task_episodes=sum(episodes.values()),
        phone_episodes=episodes[ActivityLabel.PHONE_IN_USE], head_down_episodes=episodes[ActivityLabel.HEAD_DOWN],
        temperature_c_avg=conditions.temperature_c_avg, noise_dbfs_avg=conditions.noise_dbfs_avg,
        posture_good_pct=round(conditions.posture_good_ratio * 100) if conditions.posture_good_ratio is not None else None,
        completion=handin.completion if handin else None, handin_confidence=handin.confidence if handin else None,
        late=handin.late if handin else None,
        finished_early=(assignment.kind is AssignmentKind.study_block and window.end_state is AssignmentState.FINISHED
                        and elapsed < assignment.expected_minutes * 60),
    )


def placeholders(numbers: ReportNumbers) -> dict[str, str]:
    """Format available values for named narrative placeholders; omit unknown facts."""
    values: dict[str, str] = {}
    for field in fields(numbers):
        value = getattr(numbers, field.name)
        if value is None:
            continue
        if field.name == 'temperature_c_avg':
            values[field.name] = f'{value:.1f} °C'
        elif field.name == 'noise_dbfs_avg':
            values[field.name] = f'{value:.1f} dBFS'
        elif isinstance(value, bool):
            values[field.name] = 'yes' if value else 'no'
        elif isinstance(value, Completion):
            values[field.name] = value.value.replace('_', ' ').lower()
        else:
            values[field.name] = str(value)
    return values
