"""Small durable local time-series store; no cloud dependency."""

import json
import logging
import sqlite3
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from .models import EventRecord, JsonObject, SamplePoint, SessionRecord

SCHEMA_VERSION = 1

logger = logging.getLogger(__name__)


class Store:
    def __init__(self, path: str | Path = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock, self.connection:
            self.connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, ts REAL NOT NULL, mode TEXT NOT NULL, session_id TEXT, data TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts);
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, ts REAL NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, ts REAL NOT NULL, data TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
            """)
        self._migrate()

    def _migrate(self) -> None:
        """Upgrade older databases to SCHEMA_VERSION in one transaction; a fresh database runs no-op updates."""
        with self.lock, self.connection:
            version = cast(int, self.connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                logger.warning("Local database schema %d is newer than this backend's schema %d; leaving it untouched",
                               version, SCHEMA_VERSION)
            elif version == 0:
                # Version 1 renamed the backend camera's vision source from the legacy "gateway" id.
                # A fresh database has no rows, so it migrates silently.
                has_rows = any(self.connection.execute(f"SELECT EXISTS(SELECT 1 FROM {table})").fetchone()[0]
                               for table in ("samples", "sessions", "events"))
                if has_rows:
                    logger.info("Migrating local database to schema %d (renaming the hardware vision source)", SCHEMA_VERSION)
                changed: dict[str, int] = {}
                for table in ("samples", "sessions", "events"):
                    cursor = self.connection.execute(f"UPDATE {table} SET data=json_set(data,'$.vision_source','hardware_camera') WHERE json_extract(data,'$.vision_source')='gateway'")
                    changed[table] = cursor.rowcount
                cursor = self.connection.execute("UPDATE sessions SET data=json_set(data,'$.end_reason','backend_restart') WHERE json_extract(data,'$.end_reason')='gateway_restart'")
                changed["session_end_reasons"] = cursor.rowcount
                self.connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                if has_rows:
                    logger.info("Migrated local database to schema %d: %s", SCHEMA_VERSION,
                                " ".join(f"{name}={count}" for name, count in changed.items()))

    def settings(self) -> JsonObject:
        with self.lock:
            row = self.connection.execute("SELECT data FROM settings WHERE id=1").fetchone()
        return cast(JsonObject, json.loads(row[0])) if row else {}

    def save_settings(self, settings: Mapping[str, object]) -> None:
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (json.dumps(settings),))

    def sample(self, timestamp: float, mode: str, session_id: str | None, data: SamplePoint) -> None:
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO samples(ts,mode,session_id,data) VALUES(?,?,?,?)", (timestamp, mode, session_id, json.dumps(data)))

    def save_session(self, session: SessionRecord, timestamp: float) -> None:
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO sessions VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (session["id"], timestamp, json.dumps(session)))

    def save_event(self, event: EventRecord, timestamp: float) -> None:
        with self.lock, self.connection:
            self.connection.execute("INSERT INTO events VALUES(?,?,?)", (event["id"], timestamp, json.dumps(event)))

    def history(self, since: float = 0.0, limit: int = 10000, mode: str | None = None) -> list[SamplePoint]:
        with self.lock:
            rows = self.connection.execute("SELECT data FROM (SELECT ts,data FROM samples WHERE ts>=? AND (? IS NULL OR mode=?) ORDER BY ts DESC LIMIT ?) ORDER BY ts", (since, mode, mode, limit)).fetchall()
        return [cast(SamplePoint, json.loads(row[0])) for row in rows]

    def sessions(self, limit: int = 200, mode: str | None = None) -> list[SessionRecord]:
        with self.lock:
            rows = self.connection.execute("SELECT data FROM sessions WHERE (? IS NULL OR json_extract(data,'$.mode')=?) ORDER BY ts DESC LIMIT ?", (mode, mode, limit)).fetchall()
        return [cast(SessionRecord, json.loads(row[0])) for row in rows]

    def get_session(self, session_id: str) -> SessionRecord | None:
        with self.lock:
            row = self.connection.execute("SELECT data FROM sessions WHERE id=?", (session_id,)).fetchone()
        return cast(SessionRecord, json.loads(row[0])) if row else None

    def events(self, limit: int = 200, mode: str | None = None) -> list[EventRecord]:
        with self.lock:
            rows = self.connection.execute("SELECT data FROM events WHERE (? IS NULL OR json_extract(data,'$.mode')=?) ORDER BY ts DESC, rowid DESC LIMIT ?", (mode, mode, limit)).fetchall()
        return [cast(EventRecord, json.loads(row[0])) for row in rows]

    def latest_event_cursor(self) -> int:
        with self.lock:
            return cast(int, self.connection.execute("SELECT COALESCE(MAX(rowid),0) FROM events").fetchone()[0])

    def events_after(self, cursor: int = 0, limit: int = 500) -> list[tuple[int, EventRecord]]:
        """Ordered internal outbox cursor; public event IDs remain opaque UUIDs."""
        with self.lock:
            rows = self.connection.execute("SELECT rowid,data FROM events WHERE rowid>? ORDER BY rowid LIMIT ?", (cursor, limit)).fetchall()
        return [(cast(int, row[0]), cast(EventRecord, json.loads(row[1]))) for row in rows]

    def prune(self, before: float) -> None:
        with self.lock, self.connection:
            self.connection.execute("DELETE FROM samples WHERE ts<?", (before,))

    def close(self) -> None:
        with self.lock:
            self.connection.close()
