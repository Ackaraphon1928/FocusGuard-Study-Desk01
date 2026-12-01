"""Fixed fallback language; numbers are always rendered from report facts."""
from __future__ import annotations

from parentsense_contracts.assignment import AssignmentKind
from parentsense_contracts.family import ReportPersona

_SITUATIONS = ('complete', 'partial', 'finished_early', 'off_task_heavy', 'default')
_SUPPORTIVE = {
    'complete': '{on_task_min} minutes on task. You completed the work; well done.',
    'partial': '{on_task_min} minutes on task. You made progress; take the next step when you can.',
    'finished_early': 'You finished after {elapsed_min} of {expected_min} minutes. Notice what helped you work.',
    'off_task_heavy': '{on_task_min} minutes on task and {off_task_min} minutes off task. A small reset may help.',
    'default': '{on_task_min} minutes on task. Thank you for putting in the time.',
}
_ASIAN = {
    'complete': '{on_task_min} minutes on task. Complete. This is what I expect every time.',
    'partial': '{on_task_min} minutes on task. Keep going; the work will not finish itself.',
    'finished_early': 'Finished early, {elapsed_min} of {expected_min} minutes. Early is not finished.',
    'off_task_heavy': '{on_task_min} minutes on task. Good. But {off_task_min} minutes off task? The work needs attention.',
    'default': '{on_task_min} minutes on task. Good. Keep up the effort.',
}
TEMPLATES = {(persona, kind, situation): texts[situation]
             for persona, texts in ((ReportPersona.supportive, _SUPPORTIVE), (ReportPersona.asian_parent, _ASIAN))
             for kind in AssignmentKind for situation in _SITUATIONS}
