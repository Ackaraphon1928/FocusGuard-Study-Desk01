import json
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from backend.parentsense.store import AssignmentStore, load_fixture
from backend.parentsense.types import (
    LedgerSnapshot,
    Transition,
    snapshot_from_json,
    snapshot_to_json,
)
from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.ledger import (
    ConditionsSummary,
    LedgerCategory,
    LedgerRun,
    LedgerTotals,
    UnverifiedReason,
    WindowSummary,
)

FIXTURE = Path(__file__).parent / "fixtures" / "assignments_demo.json"
ICT = timezone(timedelta(hours=7))
T0 = datetime(2026, 12, 1, 16, 0, tzinfo=ICT)


def make_assignment(**overrides: object) -> Assignment:
    base: dict[str, object] = {
        "assignment_id": "a1",
        "household_id": "hh1",
        "thing_id": "desk001",
        "student_id": "s1",
        "created_by": "g1",
        "kind": "study_block",
        "title": "Read chapter 3",
        "subject": "History",
        "work_type": "paper",
        "start_after": T0.isoformat(),
        "due_by": (T0 + timedelta(hours=1)).isoformat(),
        "expected_minutes": 30,
        "handin_methods": [],
        "handin_default": None,
        "allow_late": False,
    }
    base.update(overrides)
    return Assignment.model_validate(base, strict=False)


def make_summary() -> WindowSummary:
    return WindowSummary(
        assignment_id="a1",
        attempt=1,
        started_at=T0,
        ended_at=T0 + timedelta(minutes=30),
        end_state=AssignmentState.FINISHED,
        totals=LedgerTotals(
            seconds={c: 0 for c in LedgerCategory} | {LedgerCategory.on_task: 1800},
            unverified_by_reason={},
        ),
        phone_parked_seconds=0,
        conditions=ConditionsSummary(
            temperature_c_avg=None,
            humidity_percent_avg=None,
            noise_dbfs_avg=None,
            posture_good_ratio=None,
            motion_episodes=None,
            posture_warnings=0,
        ),
        handin_id=None,
        clock_unsynced=False,
        lock_violations=0,
    )


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ps.db"
        self.store = AssignmentStore(self.path)
        self.addCleanup(self.store.close)


class AssignmentRows(StoreCase):
    def test_round_trip(self) -> None:
        a = make_assignment(
            kind="homework",
            handin_methods=["photo", "mark_done"],
            handin_default="photo",
            seen_at=T0.isoformat(),
        )
        self.store.upsert(a)
        self.assertEqual(self.store.get("a1"), a)
        self.assertEqual(self.store.all(), [a])
        self.assertIsNone(self.store.get("nope"))

    def test_upsert_keeps_stored_state(self) -> None:
        self.store.upsert(make_assignment(state="ACTIVE"))
        self.store.upsert(make_assignment(title="Renamed"))
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.title, "Renamed")
        self.assertEqual(got.state, AssignmentState.ACTIVE)
        self.store.upsert(make_assignment(title="Again", state="SCHEDULED"))
        again = self.store.get("a1")
        assert again is not None
        self.assertEqual(again.state, AssignmentState.ACTIVE)

    def test_save_writes_body_and_state(self) -> None:
        self.store.upsert(make_assignment())
        self.store.save(make_assignment(state="ACTIVE", redo_count=1))
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.state, AssignmentState.ACTIVE)
        self.assertEqual(got.redo_count, 1)
        self.store.save(make_assignment(assignment_id="a2", state="PAUSED"))
        self.assertEqual(len(self.store.all()), 2)
        # an upsert after a save keeps the saved state
        self.store.upsert(make_assignment(title="Edited"))
        again = self.store.get("a1")
        assert again is not None
        self.assertEqual((again.title, again.state), ("Edited", AssignmentState.ACTIVE))

    def test_all_is_ordered_by_start(self) -> None:
        late = make_assignment(
            assignment_id="late",
            start_after=(T0 + timedelta(hours=3)).isoformat(),
            due_by=(T0 + timedelta(hours=4)).isoformat(),
        )
        self.store.upsert(late)
        self.store.upsert(make_assignment(assignment_id="early"))
        self.assertEqual([a.assignment_id for a in self.store.all()], ["early", "late"])

    def test_reopen_keeps_everything(self) -> None:
        a = make_assignment()
        self.store.upsert(a)
        self.store.set_kv("k", "v")
        self.store.record_transition(
            Transition("a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, T0, "start")
        )
        snap = LedgerSnapshot("a1", 1, T0)
        self.store.save_ledger("a1", 1, snap, T0)
        self.store.close()
        reopened = AssignmentStore(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get("a1"), a)
        self.assertEqual(reopened.get_kv("k"), "v")
        self.assertEqual(len(reopened.transitions("a1")), 1)
        self.assertEqual(reopened.load_ledger("a1", 1), (snap, T0))


class Transitions(StoreCase):
    def test_round_trip_in_order_with_summary(self) -> None:
        first = Transition("a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, T0, "start")
        second = Transition(
            "a1",
            1,
            AssignmentState.ACTIVE,
            AssignmentState.FINISHED,
            T0 + timedelta(minutes=30),
            "done",
            make_summary(),
        )
        other = Transition("a2", 1, AssignmentState.SCHEDULED, AssignmentState.CANCELLED, T0, "x")
        for t in (first, second, other):
            self.store.record_transition(t)
        self.assertEqual(self.store.transitions("a1"), [first, second])
        self.assertEqual(self.store.transitions("none"), [])

    def test_times_come_back_aware(self) -> None:
        self.store.record_transition(
            Transition("a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, T0, "start")
        )
        at = self.store.transitions("a1")[0].at
        self.assertIsNotNone(at.utcoffset())
        self.assertEqual(at, T0)

    def test_naive_time_rejected(self) -> None:
        naive = Transition(
            "a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, datetime(2026, 12, 1), "x"
        )
        with self.assertRaises(ValueError):
            self.store.record_transition(naive)


class Atomic(StoreCase):
    def test_save_with_transition_writes_both(self) -> None:
        active = make_assignment().model_copy(update={"state": AssignmentState.ACTIVE})
        t = Transition("a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, T0, "start")
        self.store.save_with_transition(active, t)
        self.assertEqual(self.store.get("a1"), active)
        self.assertEqual(self.store.transitions("a1"), [t])

    def test_a_failing_transition_rolls_the_assignment_back(self) -> None:
        original = make_assignment()
        self.store.save(original)
        summary = mock.Mock()
        summary.model_dump_json.side_effect = RuntimeError("boom")  # fails after the assignment write
        t = Transition("a1", 1, AssignmentState.SCHEDULED, AssignmentState.ACTIVE, T0, "start", summary)
        moved = original.model_copy(update={"state": AssignmentState.ACTIVE})
        with self.assertRaises(RuntimeError):
            self.store.save_with_transition(moved, t)
        self.assertEqual(self.store.get("a1"), original)
        self.assertEqual(self.store.transitions("a1"), [])


class Ledger(StoreCase):
    def test_snapshot_round_trip(self) -> None:
        run = LedgerRun(
            category=LedgerCategory.unverified,
            reason=UnverifiedReason.camera_dark,
            start=T0,
            seconds=60,
        )
        snap = LedgerSnapshot(
            "a1",
            2,
            T0,
            runs=(run, LedgerRun(category=LedgerCategory.on_task, reason=None, start=T0, seconds=30)),
            pending={"since": T0.isoformat(), "n": 3},
            lock_violations=2,
            clock_unsynced=True,
        )
        self.assertEqual(snapshot_from_json(snapshot_to_json(snap)), snap)
        self.store.save_ledger("a1", 2, snap, T0)
        self.assertEqual(self.store.load_ledger("a1", 2), (snap, T0))
        self.assertIsNone(self.store.load_ledger("a1", 1))

    def test_save_replaces(self) -> None:
        self.store.save_ledger("a1", 1, LedgerSnapshot("a1", 1, T0), T0)
        later = T0 + timedelta(seconds=5)
        self.store.save_ledger("a1", 1, LedgerSnapshot("a1", 1, T0, lock_violations=4), later)
        loaded = self.store.load_ledger("a1", 1)
        assert loaded is not None
        self.assertEqual(loaded[0].lock_violations, 4)
        self.assertEqual(loaded[1], later)

    def test_naive_checkpoint_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.save_ledger("a1", 1, LedgerSnapshot("a1", 1, T0), datetime(2026, 12, 1))

    def test_naive_snapshot_start_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.save_ledger("a1", 1, LedgerSnapshot("a1", 1, datetime(2026, 12, 1)), T0)


class Kv(StoreCase):
    def test_get_set_overwrite(self) -> None:
        self.assertIsNone(self.store.get_kv("x"))
        self.store.set_kv("x", "1")
        self.store.set_kv("x", "2")
        self.assertEqual(self.store.get_kv("x"), "2")


class Fixture(StoreCase):
    def test_demo_fixture_loads(self) -> None:
        self.assertEqual(load_fixture(self.store, FIXTURE), 2)
        items = self.store.all()
        self.assertEqual([a.title for a in items], ["Read chapter 3", "Math worksheet 4.2"])
        self.assertEqual({a.thing_id for a in items}, {"desk001"})
        self.assertEqual(items[0].expected_minutes, 30)
        self.assertEqual(items[1].expected_minutes, 45)
        self.assertEqual([m.value for m in items[1].handin_methods], ["photo", "mark_done"])

    def test_loading_twice_is_idempotent(self) -> None:
        self.assertEqual(load_fixture(self.store, FIXTURE), 2)
        self.assertEqual(load_fixture(self.store, FIXTURE), 0)
        self.assertEqual(len(self.store.all()), 2)

    def test_reloading_keeps_stored_progress(self) -> None:
        load_fixture(self.store, FIXTURE)
        seen = T0 + timedelta(minutes=5)
        progressed = (self.store.get("a-demo-read") or make_assignment()).model_copy(
            update={"state": AssignmentState.FINISHED, "redo_count": 2, "seen_at": seen}
        )
        self.store.save(progressed)
        load_fixture(self.store, FIXTURE)
        load_fixture(self.store, FIXTURE, today=date(2027, 1, 20))
        self.assertEqual(self.store.get("a-demo-read"), progressed)

    def test_today_moves_each_item_by_whole_days(self) -> None:
        self.assertEqual(load_fixture(self.store, FIXTURE, today=date(2027, 1, 20)), 2)
        read, math = self.store.all()
        self.assertEqual(read.start_after, datetime(2027, 1, 20, 16, 0, tzinfo=ICT))
        self.assertEqual(read.due_by, datetime(2027, 1, 20, 17, 0, tzinfo=ICT))
        self.assertEqual(math.start_after, datetime(2027, 1, 20, 17, 30, tzinfo=ICT))
        self.assertEqual(math.due_by, datetime(2027, 1, 20, 19, 30, tzinfo=ICT))

    def test_today_can_move_an_item_back(self) -> None:
        load_fixture(self.store, FIXTURE, today=date(2026, 11, 3))
        self.assertEqual(self.store.all()[0].start_after, datetime(2026, 11, 3, 16, 0, tzinfo=ICT))

    def test_insert_if_absent(self) -> None:
        a = make_assignment()
        self.assertTrue(self.store.insert_if_absent(a))
        self.assertFalse(self.store.insert_if_absent(a.model_copy(update={"title": "changed"})))
        self.assertEqual(self.store.get("a1"), a)

    def _write(self, payload: object) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "bad.json"
        path.write_text(json.dumps(payload))
        return path

    def test_invalid_item_names_its_index(self) -> None:
        items = json.loads(FIXTURE.read_text())
        bad_home = dict(items[1], assignment_id="bad", handin_methods=[], handin_default=None)
        with self.assertRaisesRegex(ValueError, "item 0"):
            load_fixture(self.store, self._write([bad_home]))
        with self.assertRaisesRegex(ValueError, "item 2"):
            load_fixture(self.store, self._write([*items, bad_home]))
        self.assertEqual(self.store.all(), [])  # nothing is stored when any item is invalid

    def test_non_list_rejected(self) -> None:
        with self.assertRaises(ValueError):
            load_fixture(self.store, self._write({"nope": 1}))

    def test_unreadable_json_rejected(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "broken.json"
        path.write_text("{")
        with self.assertRaises(ValueError):
            load_fixture(self.store, path)


if __name__ == "__main__":
    unittest.main()
