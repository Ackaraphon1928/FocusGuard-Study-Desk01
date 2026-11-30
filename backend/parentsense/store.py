"""SQLite persistence for ParentSense assignments, ledger checkpoints and transitions.

``AssignmentStore`` opens its own connection on the backend database file (WAL, so it coexists
with ``backend.storage.Store``). FastAPI handlers and the runtime tick call it from different
threads, hence ``check_same_thread=False`` and one lock around every statement. Times are stored
as ISO 8601 UTC text; every datetime must be timezone-aware.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import cast

from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.ledger import WindowSummary
from parentsense_contracts.shadow import Decision

from .types import LedgerSnapshot, Transition, snapshot_from_json, snapshot_to_json

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ps_assignments (
    id TEXT PRIMARY KEY, body TEXT, state TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS ps_ledger (
    assignment_id TEXT, attempt INTEGER, snapshot TEXT, checkpoint_at TEXT,
    PRIMARY KEY (assignment_id, attempt));
CREATE TABLE IF NOT EXISTS ps_transitions (
    seq INTEGER PRIMARY KEY, assignment_id TEXT, attempt INTEGER, from_state TEXT,
    to_state TEXT, at TEXT, reason TEXT, summary TEXT);
CREATE INDEX IF NOT EXISTS ps_transitions_assignment ON ps_transitions(assignment_id, seq);
CREATE TABLE IF NOT EXISTS ps_kv (key TEXT PRIMARY KEY, value TEXT);
"""


def _utc_text(moment: datetime) -> str:
    if moment.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return moment.astimezone(UTC).isoformat()


def _parse(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _now() -> datetime:
    return datetime.now(UTC)


class AssignmentStore:
    def __init__(self, path: str | Path, now: Callable[[], datetime] = _now) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._now = now
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._connection:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    # -- assignments ------------------------------------------------------------------------

    def upsert(self, a: Assignment) -> None:
        """Insert or replace the body. An existing row keeps its stored state (the edge owns it)."""
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT state FROM ps_assignments WHERE id=?", (a.assignment_id,)
            ).fetchone()
            if row is not None:
                a = a.model_copy(update={"state": AssignmentState(cast(str, row[0]))})
            self._connection.execute(
                "INSERT INTO ps_assignments(id, body, state, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET body=excluded.body, state=excluded.state, "
                "updated_at=excluded.updated_at",
                (a.assignment_id, a.model_dump_json(), a.state.value, _utc_text(self._now())),
            )

    def save(self, a: Assignment) -> None:
        """Insert or replace the body and the state column together (the lifecycle's write)."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO ps_assignments(id, body, state, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET body=excluded.body, state=excluded.state, "
                "updated_at=excluded.updated_at",
                (a.assignment_id, a.model_dump_json(), a.state.value, _utc_text(self._now())),
            )

    def insert_if_absent(self, a: Assignment) -> bool:
        """Insert ``a`` only when its id is not stored yet; True when it was inserted. A stored
        row (its state, redo count, seen time, times) is never touched."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT INTO ps_assignments(id, body, state, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO NOTHING",
                (a.assignment_id, a.model_dump_json(), a.state.value, _utc_text(self._now())),
            )
        return cursor.rowcount == 1

    def get(self, assignment_id: str) -> Assignment | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT body FROM ps_assignments WHERE id=?", (assignment_id,)
            ).fetchone()
        return None if row is None else Assignment.model_validate_json(cast(str, row[0]))

    def all(self) -> list[Assignment]:
        with self._lock:
            rows = self._connection.execute("SELECT body FROM ps_assignments").fetchall()
        items = [Assignment.model_validate_json(cast(str, row[0])) for row in rows]
        return sorted(items, key=lambda a: (a.start_after, a.assignment_id))

    # -- transitions ------------------------------------------------------------------------

    def record_transition(self, t: Transition) -> None:
        with self._lock, self._connection:
            self._insert_transition(t)

    def save_with_transition(
        self, a: Assignment, t: Transition, *, decision: tuple[int, Decision] | None = None,
    ) -> None:
        """Save the assignment and its transition and decision together."""
        at = _utc_text(t.at)  # reject a naive time before anything is written
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO ps_assignments(id, body, state, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET body=excluded.body, state=excluded.state, "
                "updated_at=excluded.updated_at",
                (a.assignment_id, a.model_dump_json(), a.state.value, _utc_text(self._now())),
            )
            self._insert_transition(t, at)
            if decision is not None:
                attempt, applied = decision
                self._write_kv(f"handin_decision:{a.assignment_id}:{attempt}", applied.model_dump_json())

    def handin_decision(self, assignment_id: str, attempt: int) -> Decision | None:
        raw = self.get_kv(f"handin_decision:{assignment_id}:{attempt}")
        return Decision.model_validate_json(raw) if raw is not None else None

    def _insert_transition(self, t: Transition, at: str | None = None) -> None:
        summary = None if t.summary is None else t.summary.model_dump_json()
        self._connection.execute(
            "INSERT INTO ps_transitions(assignment_id, attempt, from_state, to_state, at, "
            "reason, summary) VALUES(?,?,?,?,?,?,?)",
            (t.assignment_id, t.attempt, t.from_state.value, t.to_state.value, at or _utc_text(t.at), t.reason, summary),
        )

    def transitions(self, assignment_id: str) -> list[Transition]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT assignment_id, attempt, from_state, to_state, at, reason, summary "
                "FROM ps_transitions WHERE assignment_id=? ORDER BY seq",
                (assignment_id,),
            ).fetchall()
        return [
            Transition(
                assignment_id=cast(str, r[0]),
                attempt=cast(int, r[1]),
                from_state=AssignmentState(cast(str, r[2])),
                to_state=AssignmentState(cast(str, r[3])),
                at=_parse(cast(str, r[4])),
                reason=cast(str, r[5]),
                summary=None if r[6] is None else WindowSummary.model_validate_json(cast(str, r[6])),
            )
            for r in rows
        ]

    # -- ledger checkpoints -----------------------------------------------------------------

    def save_ledger(
        self, assignment_id: str, attempt: int, snapshot: LedgerSnapshot, checkpoint_at: datetime
    ) -> None:
        checkpoint = _utc_text(checkpoint_at)
        _utc_text(snapshot.started_at)  # reject naive times before they are persisted
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO ps_ledger(assignment_id, attempt, snapshot, checkpoint_at) "
                "VALUES(?,?,?,?) ON CONFLICT(assignment_id, attempt) DO UPDATE SET "
                "snapshot=excluded.snapshot, checkpoint_at=excluded.checkpoint_at",
                (assignment_id, attempt, snapshot_to_json(snapshot), checkpoint),
            )

    def load_ledger(self, assignment_id: str, attempt: int) -> tuple[LedgerSnapshot, datetime] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT snapshot, checkpoint_at FROM ps_ledger WHERE assignment_id=? AND attempt=?",
                (assignment_id, attempt),
            ).fetchone()
        if row is None:
            return None
        return snapshot_from_json(cast(str, row[0])), _parse(cast(str, row[1]))

    # -- key/value --------------------------------------------------------------------------

    def get_kv(self, key: str) -> str | None:
        with self._lock:
            row = self._connection.execute("SELECT value FROM ps_kv WHERE key=?", (key,)).fetchone()
        return None if row is None else cast(str, row[0])

    def set_kv(self, key: str, value: str) -> None:
        with self._lock, self._connection:
            self._write_kv(key, value)

    def _write_kv(self, key: str, value: str) -> None:
        self._connection.execute(
            "INSERT INTO ps_kv(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


BANGKOK = timezone(timedelta(hours=7), "Asia/Bangkok")  # the household default; a fixed offset, no tz database


def bangkok_today(now: datetime) -> date:
    return now.astimezone(BANGKOK).date()


def load_fixture(store: AssignmentStore, path: Path, *, today: date | None = None) -> int:
    """Load a demo fixture: a JSON list of assignment objects. Returns how many were inserted.

    Every item is validated before any is stored; an invalid file raises ``ValueError`` naming
    the first bad item (``invalid assignment at item <index>: ...``). Only items whose id is not
    stored yet are inserted, so reloading never resets a demo item's progress. With ``today`` each
    item's times move by whole days so that its ``start_after`` falls on that Bangkok date.
    """
    try:
        raw = cast(object, json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read fixture {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise ValueError("fixture must be a JSON list of assignments")
    items = cast("list[object]", raw)
    parsed: list[Assignment] = []
    for index, item in enumerate(items):
        try:
            parsed.append(Assignment.model_validate(item, strict=False))
        except ValueError as exc:  # pydantic.ValidationError is a ValueError
            raise ValueError(f"invalid assignment at item {index}: {exc}") from exc
    inserted = 0
    for assignment in parsed:
        if today is not None:
            shift = timedelta(days=(today - bangkok_today(assignment.start_after)).days)
            assignment = assignment.model_copy(
                update={"start_after": assignment.start_after + shift, "due_by": assignment.due_by + shift}
            )
        inserted += store.insert_if_absent(assignment)
    return inserted
