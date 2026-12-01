"""Stable, explicitly fictional comparison for the Asian Parent persona."""
from __future__ import annotations

import hashlib

from .numbers import ReportNumbers


def cousin_line(numbers: ReportNumbers, *, household_id: str, assignment_id: str,
                cousin_name: str | None) -> tuple[str, str]:
    digest = hashlib.sha256(f'{household_id}:{assignment_id}'.encode('utf-8')).digest()
    factor = 1.10 + 0.25 * (int.from_bytes(digest[:8], 'big') / 2**64)
    minutes = 5 * round(numbers.on_task_min * factor / 5)
    name = cousin_name.strip() if cousin_name and cousin_name.strip() else 'Your cousin'
    return f'{name} did {minutes} min on the same kind of work.', 'Cousin is fictional. Comparison for fun.'
