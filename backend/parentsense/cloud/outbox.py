"""Bounded SQLite queue. Delivery deletes rows by id, including across reconnects."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Literal, cast

from parentsense_contracts.cmd import CommandAck
from parentsense_contracts.mqtt import Envelope

Qos = Literal[0, 1]


@dataclass(frozen=True)
class OutboxRow:
    id: int
    topic: str
    payload_json: str
    qos: Qos
    enqueued_at: datetime


class Outbox:
    def __init__(self, path: Path, *, max_rows: int = 50_000) -> None:
        if max_rows < 1:
            raise ValueError("max_rows must be positive")
        self._max_rows = max_rows
        self._lock = Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS ps_outbox (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL, payload_json TEXT NOT NULL,
                    qos INTEGER NOT NULL, enqueued_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ps_outbox_qos ON ps_outbox(qos, id);
                CREATE TABLE IF NOT EXISTS ps_outbox_stats (
                    id INTEGER PRIMARY KEY CHECK (id = 1), dropped INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO ps_outbox_stats VALUES (1, 0);
                CREATE TABLE IF NOT EXISTS ps_outbox_transition_cursor (
                    assignment_id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL
                );
            """)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def enqueue(self, topic: str, message: Envelope, *, qos: Qos) -> None:
        self._enqueue_json(topic, message.model_dump_json(), message.ts, qos)

    def enqueue_ack(self, topic: str, ack: CommandAck) -> None:
        self._enqueue_json(topic, ack.model_dump_json(), ack.at, 1)

    def transition_cursor(self, assignment_id: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT ordinal FROM ps_outbox_transition_cursor WHERE assignment_id = ?", (assignment_id,),
            ).fetchone()
            return 0 if row is None else cast(int, row[0])

    def enqueue_transition(self, topic: str, message: Envelope, ordinal: int) -> None:
        assert message.assignment_id is not None
        self._enqueue_json(topic, message.model_dump_json(), message.ts, 1, (message.assignment_id, ordinal))

    def _enqueue_json(
        self, topic: str, payload: str, at: datetime, qos: Qos,
        transition: tuple[str, int] | None = None,
    ) -> None:
        with self._lock, self._db:
            if transition is not None:
                cursor = self._db.execute(
                    "INSERT INTO ps_outbox_transition_cursor VALUES (?, ?) "
                    "ON CONFLICT(assignment_id) DO UPDATE SET ordinal = excluded.ordinal "
                    "WHERE excluded.ordinal > ps_outbox_transition_cursor.ordinal",
                    transition,
                )
                if cursor.rowcount == 0:
                    return
            self._db.execute(
                "INSERT INTO ps_outbox(topic, payload_json, qos, enqueued_at) VALUES (?, ?, ?, ?)",
                (topic, payload, qos, at.astimezone(UTC).isoformat()),
            )
            excess = self._count() - self._max_rows
            if excess > 0:
                self._db.execute(
                    "DELETE FROM ps_outbox WHERE id IN (SELECT id FROM ps_outbox ORDER BY qos, id LIMIT ?)",
                    (excess,),
                )
                self._db.execute("UPDATE ps_outbox_stats SET dropped = dropped + ?", (excess,))

    def peek(self, limit: int) -> list[OutboxRow]:
        if limit <= 0:
            return []
        with self._lock:
            rows = self._db.execute(
                "SELECT id, topic, payload_json, qos, enqueued_at FROM ps_outbox ORDER BY id LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            OutboxRow(row_id, topic, payload, qos, datetime.fromisoformat(at))
            for row_id, topic, payload, qos, at in cast(list[tuple[int, str, str, Qos, str]], rows)
        ]

    def ack(self, row_ids: Sequence[int]) -> None:
        with self._lock, self._db:
            self._db.executemany("DELETE FROM ps_outbox WHERE id = ?", ((row_id,) for row_id in row_ids))

    def _count(self) -> int:
        return cast(int, self._db.execute("SELECT COUNT(*) FROM ps_outbox").fetchone()[0])

    def depth(self) -> int:
        with self._lock:
            return self._count()

    def dropped(self) -> int:
        with self._lock:
            return cast(int, self._db.execute("SELECT dropped FROM ps_outbox_stats").fetchone()[0])
