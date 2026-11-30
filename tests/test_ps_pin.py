import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.parentsense.lifecycle import AssignmentConflict
from backend.parentsense.pin import (
    ADMIN_COOKIE,
    ADMIN_SESSION_TTL,
    AdminSessions,
    PinStore,
    TooManyTries,
)
from backend.parentsense.store import AssignmentStore

T0 = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
PIN = "123456"


class PinCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ps.db"
        self.store = AssignmentStore(self.path)
        self.addCleanup(self.store.close)
        self.pins = PinStore(self.store)


class Setting(PinCase):
    def test_not_set_initially(self) -> None:
        self.assertFalse(self.pins.is_set())

    def test_pin_format(self) -> None:
        for bad in ["", "12345", "1234567", "abcdef", "12345a", "12 456", "١٢٣٤٥٦", "１２３４５６", "123456\n"]:
            with self.subTest(pin=bad), self.assertRaises(ValueError):
                self.pins.set_pin(bad)
        self.assertFalse(self.pins.is_set())
        self.pins.set_pin(PIN)
        self.assertTrue(self.pins.is_set())

    def test_second_set_conflicts_and_keeps_the_first(self) -> None:
        self.pins.set_pin(PIN)
        with self.assertRaises(AssignmentConflict):
            self.pins.set_pin("654321")
        self.assertTrue(self.pins.verify(PIN, T0))
        self.assertFalse(self.pins.verify("654321", T0))

    def test_pin_not_stored_plain(self) -> None:
        self.pins.set_pin(PIN)
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT key, value FROM ps_kv").fetchall()
        self.assertTrue(rows)
        # structural, not substring: the random hex salt and hash can contain any digit run
        self.assertEqual([key for key, _ in rows], ["pin.record"])
        record = json.loads(rows[0][1])
        self.assertEqual(set(record), {"salt", "hash", "n", "r", "p", "dklen"})
        for field in ("salt", "hash"):
            self.assertIsInstance(record[field], str)
            self.assertNotEqual(record[field], PIN)
        self.assertEqual(len(bytes.fromhex(record["salt"])), 16)
        self.assertEqual(len(bytes.fromhex(record["hash"])), record["dklen"])
        self.assertNotEqual(record["hash"], PIN.encode().hex())

    def test_scrypt_params_are_stored_with_the_hash(self) -> None:
        self.pins.set_pin(PIN)
        with sqlite3.connect(self.path) as db:
            blob = " ".join(f"{k} {v}" for k, v in db.execute("SELECT key, value FROM ps_kv"))
        for token in ("16384", "salt", "hash", "\"r\": 8"):
            self.assertIn(token, blob)

    def test_salts_differ_between_installs(self) -> None:
        def stored(pin_store: PinStore, path: Path) -> list[tuple[str, str]]:
            pin_store.set_pin(PIN)
            with sqlite3.connect(path) as db:
                return db.execute("SELECT key, value FROM ps_kv ORDER BY key").fetchall()

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        other_path = Path(other.name) / "ps.db"
        other_store = AssignmentStore(other_path)
        self.addCleanup(other_store.close)
        self.assertNotEqual(stored(self.pins, self.path), stored(PinStore(other_store), other_path))


class Verifying(PinCase):
    def setUp(self) -> None:
        super().setUp()
        self.pins.set_pin(PIN)

    def test_right_and_wrong(self) -> None:
        self.assertTrue(self.pins.verify(PIN, T0))
        self.assertFalse(self.pins.verify("000000", T0))
        self.assertFalse(self.pins.verify("not a pin", T0))
        self.assertFalse(self.pins.verify("١٢٣٤٥٦", T0))

    def test_verify_without_a_pin_is_false(self) -> None:
        fresh = tempfile.TemporaryDirectory()
        self.addCleanup(fresh.cleanup)
        other = AssignmentStore(Path(fresh.name) / "ps.db")
        self.addCleanup(other.close)
        self.assertFalse(PinStore(other).verify(PIN, T0))

    def test_pin_verify_and_rate_limit(self) -> None:
        for i in range(4):
            self.assertFalse(self.pins.verify("000000", T0 + timedelta(seconds=i)))
        with self.assertRaises(TooManyTries):
            self.pins.verify("000000", T0 + timedelta(seconds=4))
        # even the right PIN is refused while 5 failures sit in the window
        with self.assertRaises(TooManyTries):
            self.pins.verify(PIN, T0 + timedelta(minutes=5))
        # the first failure ages out after 10 min from it, the last at T0+4s+10min
        self.assertTrue(self.pins.verify(PIN, T0 + timedelta(minutes=10, seconds=5)))

    def test_failures_age_out_individually(self) -> None:
        for i in range(4):
            self.assertFalse(self.pins.verify("000000", T0 + timedelta(minutes=i * 3)))
        # at +12 min only the failures from +3, +6, +9 remain, so a fifth failure is just a failure
        self.assertFalse(self.pins.verify("000000", T0 + timedelta(minutes=12)))

    def test_success_clears_the_failures(self) -> None:
        for i in range(4):
            self.assertFalse(self.pins.verify("000000", T0 + timedelta(seconds=i)))
        self.assertTrue(self.pins.verify(PIN, T0 + timedelta(seconds=10)))
        for i in range(4):
            self.assertFalse(self.pins.verify("000000", T0 + timedelta(seconds=20 + i)))
        with self.assertRaises(TooManyTries):
            self.pins.verify("000000", T0 + timedelta(seconds=30))

    def test_rate_limit_survives_a_restart(self) -> None:
        for i in range(5):
            try:
                self.pins.verify("000000", T0 + timedelta(seconds=i))
            except TooManyTries:
                pass
        reopened = PinStore(self.store)
        with self.assertRaises(TooManyTries):
            reopened.verify(PIN, T0 + timedelta(minutes=1))

    def test_failures_are_stored_pruned_and_without_the_pin(self) -> None:
        self.assertFalse(self.pins.verify("999999", T0))
        self.assertFalse(self.pins.verify("999998", T0 + timedelta(minutes=11)))
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT key, value FROM ps_kv").fetchall()
        failure_rows = [v for k, v in rows if "fail" in k]
        self.assertEqual(len(failure_rows), 1)
        stored = json.loads(failure_rows[0])
        self.assertEqual(len(stored), 1)
        # only a timestamp is kept: no guess, not even a fragment of one
        self.assertEqual(datetime.fromisoformat(stored[0]), T0 + timedelta(minutes=11))
        self.assertEqual(len(failure_rows[0]), len(json.dumps(stored)))

    def test_new_pinstore_verifies_the_stored_hash(self) -> None:
        self.assertTrue(PinStore(self.store).verify(PIN, T0))
        self.assertFalse(PinStore(self.store).verify("654321", T0))


class Sessions(unittest.TestCase):
    def test_constants(self) -> None:
        self.assertEqual(ADMIN_COOKIE, "ps_admin")
        self.assertEqual(ADMIN_SESSION_TTL, timedelta(minutes=10))

    def test_issue_and_valid(self) -> None:
        sessions = AdminSessions()
        token, expires = sessions.issue(T0)
        self.assertEqual(expires, T0 + ADMIN_SESSION_TTL)
        self.assertGreaterEqual(len(token), 32)
        self.assertTrue(sessions.valid(token, T0))
        self.assertTrue(sessions.valid(token, T0 + timedelta(minutes=9, seconds=59)))

    def test_expiry(self) -> None:
        sessions = AdminSessions()
        token, expires = sessions.issue(T0)
        self.assertFalse(sessions.valid(token, expires))
        self.assertFalse(sessions.valid(token, expires + timedelta(minutes=1)))

    def test_none_and_unknown_tokens(self) -> None:
        sessions = AdminSessions()
        sessions.issue(T0)
        self.assertFalse(sessions.valid(None, T0))
        self.assertFalse(sessions.valid("", T0))
        self.assertFalse(sessions.valid("nope", T0))

    def test_tokens_are_unique(self) -> None:
        sessions = AdminSessions()
        self.assertNotEqual(sessions.issue(T0)[0], sessions.issue(T0)[0])

    def test_valid_prunes_expired(self) -> None:
        sessions = AdminSessions()
        old, _ = sessions.issue(T0)
        fresh, _ = sessions.issue(T0 + timedelta(minutes=8))
        self.assertTrue(sessions.valid(fresh, T0 + timedelta(minutes=11)))
        self.assertFalse(sessions.valid(old, T0 + timedelta(minutes=11)))
        self.assertEqual(len(sessions), 1)

    def test_a_new_instance_has_no_sessions(self) -> None:
        token, _ = AdminSessions().issue(T0)
        self.assertFalse(AdminSessions().valid(token, T0))


if __name__ == "__main__":
    unittest.main()
