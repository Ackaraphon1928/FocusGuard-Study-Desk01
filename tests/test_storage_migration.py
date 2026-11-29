"""SQLite schema migrations: version-0 rows with the legacy "gateway" id are renamed once."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.storage import SCHEMA_VERSION, Store


LEGACY_SAMPLE = {"vision_source": "gateway", "mode": "hardware"}
LEGACY_SESSION = {"id": "s1", "vision_source": "gateway", "end_reason": "gateway_restart", "mode": "hardware"}
LEGACY_EVENT = {"id": "e1", "vision_source": "gateway", "mode": "hardware"}
DEMO_SAMPLE = {"vision_source": "simulated"}


def build_version_zero(path: Path) -> None:
    """The pre-migration schema with raw rows, exactly as an old backend left them."""
    connection = sqlite3.connect(path)
    with connection:
        connection.executescript("""
            CREATE TABLE settings (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
            CREATE TABLE samples (id INTEGER PRIMARY KEY, ts REAL NOT NULL, mode TEXT NOT NULL, session_id TEXT, data TEXT NOT NULL);
            CREATE TABLE sessions (id TEXT PRIMARY KEY, ts REAL NOT NULL, data TEXT NOT NULL);
            CREATE TABLE events (id TEXT PRIMARY KEY, ts REAL NOT NULL, data TEXT NOT NULL);
        """)
        connection.execute("INSERT INTO samples(ts,mode,session_id,data) VALUES(?,?,?,?)", (1.0, "hardware", "s1", json.dumps(LEGACY_SAMPLE)))
        connection.execute("INSERT INTO samples(ts,mode,session_id,data) VALUES(?,?,?,?)", (2.0, "demo", None, json.dumps(DEMO_SAMPLE)))
        connection.execute("INSERT INTO sessions VALUES(?,?,?)", ("s1", 1.0, json.dumps(LEGACY_SESSION)))
        connection.execute("INSERT INTO events VALUES(?,?,?)", ("e1", 1.0, json.dumps(LEGACY_EVENT)))
    connection.close()


def raw_rows(path: Path) -> dict[str, list[tuple[object, ...]]]:
    connection = sqlite3.connect(path)
    try:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in ("settings", "samples", "sessions", "events")}
    finally:
        connection.close()


class StorageMigrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "focusguard.sqlite3"
        build_version_zero(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def test_migration_renames_gateway_rows(self):
        store = Store(self.path)
        try:
            history = store.history()
            self.assertEqual(history[0]["vision_source"], "hardware_camera")
            self.assertEqual(history[1]["vision_source"], "simulated")
            session = store.get_session("s1")
            assert session is not None
            self.assertEqual(session["vision_source"], "hardware_camera")
            self.assertEqual(session["end_reason"], "backend_restart")
            self.assertEqual(store.events()[0]["vision_source"], "hardware_camera")
            self.assertEqual(store.connection.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            store.close()

    def test_migration_is_idempotent(self):
        Store(self.path).close()
        first = raw_rows(self.path)
        Store(self.path).close()
        self.assertEqual(raw_rows(self.path), first)
        connection = sqlite3.connect(self.path)
        try:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            connection.close()

    def test_version_gate_skips_already_migrated_database(self):
        Store(self.path).close()
        connection = sqlite3.connect(self.path)
        with connection:
            connection.execute("INSERT INTO samples(ts,mode,session_id,data) VALUES(?,?,?,?)", (3.0, "hardware", None, json.dumps(LEGACY_SAMPLE)))
        connection.close()
        store = Store(self.path)
        try:
            raw = store.connection.execute("SELECT data FROM samples WHERE ts=3.0").fetchone()[0]
            self.assertEqual(json.loads(raw)["vision_source"], "gateway")
        finally:
            store.close()

    def test_fresh_database_starts_at_current_version(self):
        store = Store()
        try:
            self.assertEqual(SCHEMA_VERSION, 1)
            self.assertEqual(store.connection.execute("PRAGMA user_version").fetchone()[0], 1)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
