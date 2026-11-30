import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from backend.models import Settings
from backend.parentsense.clock import FixedClock
from backend.parentsense.lifecycle import AssignmentManager
from backend.parentsense.lock import COMFORT_FIELDS, Locked, WindowLock
from backend.parentsense.store import AssignmentStore
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import UnverifiedReason
from tests.test_ps_lifecycle import DUE, T0, homework, make

S = AssignmentState
PATCH_ROUTE = "PATCH /api/settings"


class LockCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = AssignmentStore(Path(tmp.name) / "ps.db")
        self.addCleanup(self.store.close)
        self.manager = AssignmentManager(self.store, FixedClock(True))
        self.lock = WindowLock(self.manager)
        self.now = T0 + timedelta(minutes=5)

    def state(self, assignment_id: str = "a1") -> AssignmentState:
        got = self.store.get(assignment_id)
        assert got is not None
        return got.state

    def assert_counted_only(self, assignment_id: str) -> None:
        """A HANDIN_PENDING violation is counted in the ledger but classifies no second."""
        ledger = self.manager.ledger(assignment_id)
        assert ledger is not None
        self.assertEqual(ledger.lock_violations, 1)
        self.assertEqual(ledger.snapshot().unconsumed_violations, ())
        self.assertNotIn(UnverifiedReason.lock_violation, {r.reason for r in ledger.runs()})


class Locking(LockCase):
    def test_locked_states(self) -> None:
        self.store.upsert(homework())
        self.assertFalse(self.lock.locked())  # SCHEDULED
        self.manager.start("a1", T0)
        self.assertTrue(self.lock.locked())  # ACTIVE
        self.manager.pause("a1", T0 + timedelta(minutes=1))
        self.assertTrue(self.lock.locked())  # PAUSED
        self.manager.resume("a1", T0 + timedelta(minutes=2))
        self.manager.begin_handin("a1", T0 + timedelta(minutes=3))
        self.assertEqual(self.state(), S.HANDIN_PENDING)
        self.assertTrue(self.lock.locked())  # HANDIN_PENDING
        self.manager.handin_recorded("a1", T0 + timedelta(minutes=4))
        self.assertEqual(self.state(), S.SUBMITTED)
        self.assertFalse(self.lock.locked())  # SUBMITTED

    def test_empty_store_is_unlocked(self) -> None:
        self.assertFalse(self.lock.locked())
        self.lock.check("POST /api/mode", self.now)  # no raise

    def test_cancelled_is_unlocked(self) -> None:
        self.store.upsert(make())
        self.manager.start("a1", T0)
        self.manager.cancel("a1", T0 + timedelta(minutes=1))
        self.assertFalse(self.lock.locked())

    def test_violation_recorded(self) -> None:
        self.store.upsert(make())
        self.manager.start("a1", T0)
        with self.assertRaises(Locked) as caught:
            self.lock.check("POST /api/mode", self.now)
        self.assertEqual(caught.exception.route, "POST /api/mode")
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.lock_violations, 1)

    def test_check_while_unlocked_records_nothing(self) -> None:
        self.store.upsert(make())
        self.lock.check("POST /api/mode", self.now)
        self.assertIsNone(self.manager.ledger("a1"))

    def test_locked_during_handin_pending_raises(self) -> None:
        self.store.upsert(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=3))
        with self.assertRaises(Locked):
            self.lock.check("POST /api/mode", self.now)
        self.assert_counted_only("a1")

    def test_violation_during_handin_pending_reaches_the_submitted_summary(self) -> None:
        self.store.upsert(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=3))
        with self.assertRaises(Locked):
            self.lock.check("POST /api/mode", self.now)
        with self.assertRaises(Locked):
            self.lock.check("POST /api/mode", self.now + timedelta(seconds=1))
        t = self.manager.handin_recorded("a1", T0 + timedelta(minutes=6))
        self.assertEqual(t.state, S.SUBMITTED)
        closing = self.store.transitions("a1")[-1]
        self.assertEqual(closing.to_state, S.SUBMITTED)
        assert closing.summary is not None
        self.assertEqual(closing.summary.lock_violations, 2)

    def test_handin_pending_violation_survives_a_restart(self) -> None:
        self.store.upsert(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=3))
        with self.assertRaises(Locked):
            self.lock.check("POST /api/mode", self.now)
        restarted = AssignmentManager(self.store, FixedClock(True))
        ledger = restarted.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.lock_violations, 1)

    def test_scheduled_item_does_not_lock(self) -> None:
        self.store.upsert(make(start_after=(DUE - timedelta(minutes=5)).isoformat()))
        self.lock.check("POST /api/mode", self.now)


class SettingsPatch(LockCase):
    def start(self) -> None:
        self.store.upsert(make())
        self.manager.start("a1", T0)

    def test_comfort_patch_allowed(self) -> None:
        self.start()
        self.lock.check_settings_patch({"break_interval_minutes": 40, "buzzer_enabled": False}, self.now)
        ledger = self.manager.ledger("a1")
        self.assertTrue(ledger is None or ledger.lock_violations == 0)

    def test_non_comfort_patch_refused_and_recorded(self) -> None:
        self.start()
        with self.assertRaises(Locked) as caught:
            self.lock.check_settings_patch({"confidence_min": 0.3}, self.now)
        self.assertEqual(caught.exception.route, PATCH_ROUTE)
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.lock_violations, 1)

    def test_mixed_patch_refused(self) -> None:
        self.start()
        with self.assertRaises(Locked):
            self.lock.check_settings_patch({"break_interval_minutes": 40, "confidence_min": 0.3}, self.now)

    def test_empty_patch_allowed(self) -> None:
        self.start()
        self.lock.check_settings_patch({}, self.now)

    def test_unlocked_allows_everything(self) -> None:
        self.lock.check_settings_patch({"confidence_min": 0.3}, self.now)

    def test_patch_locked_during_handin_pending(self) -> None:
        self.store.upsert(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=3))
        with self.assertRaises(Locked) as caught:
            self.lock.check_settings_patch({"confidence_min": 0.3}, self.now)
        self.assertEqual(caught.exception.route, PATCH_ROUTE)
        self.assert_counted_only("a1")


class ComfortList(unittest.TestCase):
    def test_every_field_is_a_settings_field(self) -> None:
        self.assertEqual(len(COMFORT_FIELDS), 13)
        self.assertLessEqual(COMFORT_FIELDS, set(Settings.model_fields))

    def test_engine_fields_are_not_comfort(self) -> None:
        self.assertNotIn("confidence_min", COMFORT_FIELDS)


if __name__ == "__main__":
    unittest.main()
