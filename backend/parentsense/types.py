"""Edge-side value types shared by the assignment store, lifecycle and ledger."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast

from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import LedgerRun, WindowSummary


@dataclass(frozen=True)
class Transition:
    assignment_id: str
    attempt: int
    from_state: AssignmentState
    to_state: AssignmentState
    at: datetime
    reason: str
    summary: WindowSummary | None = None


@dataclass(frozen=True)
class LedgerSnapshot:
    assignment_id: str
    attempt: int
    started_at: datetime
    runs: tuple[LedgerRun, ...] = ()
    # Opaque JSON-able state of an open verdict bracket; the ledger defines its contents.
    pending: Mapping[str, object] | None = None
    lock_violations: int = 0
    clock_unsynced: bool = False
    # Lock violations recorded but not yet matched to a second (each is consumed once).
    unconsumed_violations: tuple[datetime, ...] = ()
    # Break/paused/offline/NO_PERSON/UNKNOWN stretches that stop a verdict bracket, as inclusive
    # (first, last) second intervals, and the gap limit.
    closing_intervals: tuple[tuple[datetime, datetime], ...] = ()
    bracket_max_gap_s: float = 120.0
    # The newest second the ledger knows about; ``None`` in checkpoints that predate it.
    horizon: datetime | None = None


def snapshot_to_json(s: LedgerSnapshot) -> str:
    """The only place that knows the snapshot's JSON form."""
    return json.dumps({
        "assignment_id": s.assignment_id,
        "attempt": s.attempt,
        "started_at": s.started_at.isoformat(),
        "runs": [json.loads(run.model_dump_json()) for run in s.runs],
        "pending": None if s.pending is None else dict(s.pending),
        "lock_violations": s.lock_violations,
        "clock_unsynced": s.clock_unsynced,
        "unconsumed_violations": [at.isoformat() for at in s.unconsumed_violations],
        "closing_intervals": [[a.isoformat(), b.isoformat()] for a, b in s.closing_intervals],
        "bracket_max_gap_s": s.bracket_max_gap_s,
        "horizon": None if s.horizon is None else s.horizon.isoformat(),
    })


def _closing_intervals(raw: Mapping[str, object]) -> tuple[tuple[datetime, datetime], ...]:
    if "closing_intervals" in raw:
        pairs = cast("list[list[str]]", raw["closing_intervals"])
        return tuple((datetime.fromisoformat(a), datetime.fromisoformat(b)) for a, b in pairs)
    # Early checkpoints stored one entry per closing second.
    old = cast("list[str]", raw.get("closing_seconds", []))
    return tuple((at, at) for at in map(datetime.fromisoformat, old))


def snapshot_from_json(text: str) -> LedgerSnapshot:
    raw = cast("dict[str, object]", json.loads(text))
    pending = cast("Mapping[str, object] | None", raw["pending"])
    return LedgerSnapshot(
        assignment_id=cast(str, raw["assignment_id"]),
        attempt=cast(int, raw["attempt"]),
        started_at=datetime.fromisoformat(cast(str, raw["started_at"])),
        runs=tuple(LedgerRun.model_validate(run, strict=False) for run in cast("list[object]", raw["runs"])),
        pending=None if pending is None else dict(pending),
        lock_violations=cast(int, raw["lock_violations"]),
        clock_unsynced=cast(bool, raw["clock_unsynced"]),
        unconsumed_violations=tuple(
            datetime.fromisoformat(at) for at in cast("list[str]", raw.get("unconsumed_violations", []))
        ),
        closing_intervals=_closing_intervals(raw),
        bracket_max_gap_s=cast(float, raw.get("bracket_max_gap_s", 120.0)),
        horizon=None if raw.get("horizon") is None else datetime.fromisoformat(cast(str, raw["horizon"])),
    )
