import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.parentsense.clock import FixedClock
from backend.parentsense.lifecycle import AssignmentManager
from backend.parentsense.store import AssignmentStore
from parentsense_contracts.activity import ActivityLabel
from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.ledger import LedgerCategory
from parentsense_contracts.shadow import Decision
from tests.test_ps_ledger import make_input, verdict
from tests.test_ps_lifecycle import DUE, T0, homework, make

C = LedgerCategory
S = AssignmentState


class RecoveryCase(unittest.TestCase):
    synced = True

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ps.db"
        self.clock = FixedClock(self.synced)
        self.store = AssignmentStore(self.path)
        self.addCleanup(self.store.close)
        self.manager = AssignmentManager(self.store, self.clock)

    def restart(self) -> AssignmentManager:
        """A new process: same database file, nothing in memory."""
        store = AssignmentStore(self.path)
        self.addCleanup(store.close)
        self.store = store
        return AssignmentManager(store, self.clock)

    def tick_seconds(self, manager: AssignmentManager, first: int, last: int) -> None:
        for i in range(first, last + 1):
            manager.tick(T0 + timedelta(seconds=i), make_input())

    def add(self, *items: Assignment) -> None:
        for item in items:
            self.store.upsert(item)

    def seconds(self, manager: AssignmentManager, category: LedgerCategory, aid: str = "a1") -> int:
        ledger = manager.ledger(aid)
        assert ledger is not None
        return ledger.totals().seconds[category]


class Checkpoints(RecoveryCase):
    def test_start_writes_a_checkpoint(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual((loaded[0].started_at, loaded[1]), (T0, T0))

    def test_checkpoint_every_ten_seconds(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 9)
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual(loaded[1], T0)
        self.tick_seconds(self.manager, 10, 10)
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual(loaded[1], T0 + timedelta(seconds=10))
        self.assertEqual(sum(r.seconds for r in loaded[0].runs), 10)

    def test_every_transition_checkpoints(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 3)
        pause_at = T0 + timedelta(seconds=4)
        self.manager.pause("a1", pause_at)
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual((loaded[1], sum(r.seconds for r in loaded[0].runs)), (pause_at, 3))

    def test_paused_seconds_are_counted_as_paused(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 5)
        self.manager.pause("a1", T0 + timedelta(seconds=6))
        self.tick_seconds(self.manager, 7, 9)
        self.assertEqual(self.seconds(self.manager, C.paused), 3)
        self.assertEqual(self.seconds(self.manager, C.unverified), 5)

    def test_handin_pending_seconds_are_not_counted(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 5)
        self.manager.begin_handin("a1", T0 + timedelta(seconds=6))
        self.tick_seconds(self.manager, 7, 12)
        self.assertEqual(self.seconds(self.manager, C.unverified), 5)

    def test_closed_attempt_ledger_is_retrievable_after_a_restart(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 5)
        self.manager.finish("a1", T0 + timedelta(seconds=6))
        fresh = self.restart()
        self.assertEqual(self.seconds(fresh, C.unverified), 5)
        self.assertIsNone(fresh.ledger("nope"))

    def test_redo_keeps_the_old_attempts_ledger_and_starts_a_new_one(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 5)
        self.manager.begin_handin("a1", T0 + timedelta(seconds=6))
        self.manager.handin_recorded("a1", T0 + timedelta(seconds=7))
        self.manager.apply_decision(
            "a1", Decision(action="REDO", due_by=DUE + timedelta(hours=2)), T0 + timedelta(seconds=8)
        )
        old = self.manager.ledger("a1", 1)
        assert old is not None
        self.assertEqual(old.totals().seconds[C.unverified], 5)
        self.manager.start("a1", T0 + timedelta(seconds=9))
        new = self.manager.ledger("a1")
        assert new is not None
        self.assertEqual((new.attempt, new.totals().seconds[C.unverified]), (2, 0))
        self.assertEqual(self.seconds(self.manager, C.unverified), 0)
        again = self.manager.ledger("a1", 1)
        assert again is not None
        self.assertEqual(again.totals().seconds[C.unverified], 5)


class Forwarding(RecoveryCase):
    def test_lock_violations_and_verdicts_reach_the_running_ledger(self) -> None:
        self.add(make())
        self.manager.record_lock_violation(T0, "/api/settings")  # nothing running: ignored
        self.manager.record_verdict(verdict(ActivityLabel.WRITING, 0))
        self.assertIsNone(self.manager.ledger("a1"))
        self.manager.start("a1", T0)
        self.manager.record_verdict(verdict(ActivityLabel.WRITING, 0))
        self.tick_seconds(self.manager, 0, 4)
        self.manager.record_lock_violation(T0 + timedelta(seconds=5), "/api/settings")
        self.tick_seconds(self.manager, 5, 5)
        self.manager.record_verdict(verdict(ActivityLabel.WRITING, 6))
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.totals().seconds[C.on_task], 5)
        self.assertEqual(ledger.snapshot().lock_violations, 1)

    def test_unsynced_ticks_set_the_flag_for_paused_attempts_too(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0 + timedelta(seconds=1))
        self.assertIs(self.manager.clock_unsynced("a1"), False)
        self.clock.set(False)
        self.manager.tick(T0 + timedelta(seconds=2), make_input())
        self.assertIs(self.manager.clock_unsynced("a1"), True)
        self.assertEqual(self.seconds(self.manager, C.paused), 1)  # still counted

    def test_unsynced_flag_survives_a_restart(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.clock.set(False)
        self.tick_seconds(self.manager, 1, 3)
        self.manager.pause("a1", T0 + timedelta(seconds=4))
        fresh = self.restart()
        self.clock.set(True)
        fresh.recover(T0 + timedelta(seconds=10))
        self.assertIs(fresh.clock_unsynced("a1"), True)


class Recovery(RecoveryCase):
    def test_restart_adds_one_offline_run(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 25)  # checkpoints at t+10 and t+20
        fresh = self.restart()
        now = T0 + timedelta(seconds=120)
        self.assertEqual(fresh.recover(now), [])
        ledger = fresh.ledger("a1")
        assert ledger is not None
        offline = [r for r in ledger.runs() if r.category is C.offline]
        self.assertEqual([(r.start, r.seconds) for r in offline], [(T0 + timedelta(seconds=20), 100)])
        active = fresh.active()
        assert active is not None
        self.assertEqual((active.assignment_id, active.state, active.attempt), ("a1", S.ACTIVE, 1))
        self.assertEqual(len(self.store.transitions("a1")), 1)
        # a second recover adds nothing, on the same manager and on a fresh one at the same time
        fresh.recover(now)
        self.assertEqual(self.seconds(fresh, C.offline), 100)
        again = self.restart()
        again.recover(now)
        self.assertEqual(self.seconds(again, C.offline), 100)
        # ticking resumes on the same attempt
        again.tick(now + timedelta(seconds=1), make_input())
        ledger = again.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.totals().seconds[C.unverified], 20 + 1)

    def test_a_second_restart_adds_only_its_own_downtime(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 10)
        first = self.restart()
        first.recover(T0 + timedelta(seconds=100))
        second = self.restart()
        second.recover(T0 + timedelta(seconds=160))
        self.assertEqual(self.seconds(second, C.offline), 90 + 60)

    def test_paused_attempt_recovers_too(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0 + timedelta(seconds=5))
        fresh = self.restart()
        fresh.recover(T0 + timedelta(seconds=65))
        self.assertEqual(self.seconds(fresh, C.offline), 60)
        active = fresh.active()
        assert active is not None
        self.assertEqual(active.state, S.PAUSED)

    def test_no_checkpoint_starts_a_fresh_ledger_at_the_start_transition(self) -> None:
        self.add(make())
        self.manager.start("a1", T0 + timedelta(seconds=5))
        with self.store._connection, self.store._lock:  # simulate a crash before the first write
            self.store._connection.execute("DELETE FROM ps_ledger")
        fresh = self.restart()
        fresh.recover(T0 + timedelta(seconds=500))
        ledger = fresh.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.started_at, T0 + timedelta(seconds=5))
        self.assertEqual(ledger.totals().seconds[C.offline], 0)
        self.assertIsNotNone(self.store.load_ledger("a1", 1))

    def test_no_checkpoint_and_no_start_transition_begins_at_now(self) -> None:
        running = make().model_copy(update={"state": S.ACTIVE})
        self.store.save(running)
        fresh = self.restart()
        now = T0 + timedelta(seconds=30)
        fresh.recover(now)
        ledger = fresh.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.started_at, now)

    def test_a_clock_behind_the_checkpoint_adds_no_offline_run_and_flags_the_attempt(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.tick_seconds(self.manager, 1, 25)  # the checkpoint is at t+20
        fresh = self.restart()
        with self.assertLogs("backend.parentsense.lifecycle", "WARNING"):
            fresh.recover(T0 - timedelta(hours=1))
        ledger = fresh.ledger("a1")
        assert ledger is not None
        self.assertEqual(ledger.totals().seconds[C.offline], 0)
        self.assertIs(fresh.clock_unsynced("a1"), True)
        self.assertEqual(fresh.horizon(), T0 + timedelta(seconds=20))
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual(loaded[1], T0 + timedelta(seconds=20))  # not moved back: no double counting later
        self.assertTrue(loaded[0].clock_unsynced)
        later = self.restart()
        later.recover(T0 + timedelta(seconds=120))  # the clock is right again
        self.assertEqual(self.seconds(later, C.offline), 100)

    def test_the_horizon_is_the_newest_running_ledger_second(self) -> None:
        self.add(make())
        self.assertIsNone(self.manager.horizon())
        self.manager.start("a1", T0)
        self.assertIsNone(self.manager.horizon())  # nothing fed yet
        self.tick_seconds(self.manager, 1, 5)
        self.assertEqual(self.manager.horizon(), T0 + timedelta(seconds=5))
        self.manager.finish("a1", T0 + timedelta(seconds=6))
        self.assertIsNone(self.manager.horizon())

    def test_checkpoint_running_writes_the_running_ledgers_only(self) -> None:
        self.add(make("a"), make("b"))
        self.manager.start("a", T0)
        self.tick_seconds(self.manager, 1, 4)  # below the 10 s checkpoint
        self.manager.checkpoint_running(T0 + timedelta(seconds=5))
        loaded = self.store.load_ledger("a", 1)
        assert loaded is not None
        self.assertEqual((loaded[1], sum(r.seconds for r in loaded[0].runs)), (T0 + timedelta(seconds=5), 4))
        self.assertIsNone(self.store.load_ledger("b", 1))

    def test_nothing_running_recovers_nothing(self) -> None:
        self.add(make())
        fresh = self.restart()
        self.assertEqual(fresh.recover(datetime(2026, 12, 2, tzinfo=UTC)), [])
        self.assertIsNone(fresh.ledger("a1"))


if __name__ == "__main__":
    unittest.main()
