import os
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from backend.parentsense.clock import FixedClock, TimedatectlClock, clock_from_env
from backend.parentsense.lifecycle import (
    AssignmentConflict,
    AssignmentManager,
    AssignmentNotFound,
    Transition,
)
from backend.parentsense.store import AssignmentStore
from tests.test_ps_ledger import make_input
from parentsense_contracts.assignment import LATE_WINDOW, Assignment, AssignmentState
from parentsense_contracts.shadow import Decision

T0 = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
DUE = T0 + timedelta(hours=1)
S = AssignmentState


def make(assignment_id: str = "a1", **overrides: object) -> Assignment:
    base: dict[str, object] = {
        "assignment_id": assignment_id,
        "household_id": "hh1",
        "thing_id": "desk001",
        "student_id": "s1",
        "created_by": "g1",
        "kind": "study_block",
        "title": "Read chapter 3",
        "subject": "History",
        "work_type": "paper",
        "start_after": T0.isoformat(),
        "due_by": DUE.isoformat(),
        "expected_minutes": 30,
        "handin_methods": [],
        "handin_default": None,
        "allow_late": False,
    }
    base.update(overrides)
    return Assignment.model_validate(base, strict=False)


def homework(assignment_id: str = "a1", **overrides: object) -> Assignment:
    return make(
        assignment_id,
        kind="homework",
        handin_methods=["photo", "mark_done"],
        handin_default="photo",
        **overrides,
    )


class LifecycleCase(unittest.TestCase):
    synced = True

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = AssignmentStore(Path(tmp.name) / "ps.db")
        self.addCleanup(self.store.close)
        self.clock = FixedClock(self.synced)
        self.manager = AssignmentManager(self.store, self.clock)
        self.seen: list[Transition] = []
        self.manager.on_transition(self.seen.append)

    def add(self, *items: Assignment) -> None:
        for item in items:
            self.store.upsert(item)

    def state(self, assignment_id: str = "a1") -> AssignmentState:
        got = self.store.get(assignment_id)
        assert got is not None
        return got.state


class Starting(LifecycleCase):
    def test_start_then_second_start_conflicts(self) -> None:
        self.add(make("a"), make("b"))
        started = self.manager.start("a", T0 + timedelta(minutes=5))
        self.assertEqual(started.state, S.ACTIVE)
        with self.assertRaises(AssignmentConflict):
            self.manager.start("b", T0 + timedelta(minutes=6))
        self.assertEqual(self.state("b"), S.SCHEDULED)
        active = self.manager.active()
        assert active is not None
        self.assertEqual(active.assignment_id, "a")

    def test_paused_item_still_blocks_a_second_start(self) -> None:
        self.add(make("a"), make("b"))
        self.manager.start("a", T0)
        self.manager.pause("a", T0 + timedelta(minutes=1))
        with self.assertRaises(AssignmentConflict):
            self.manager.start("b", T0 + timedelta(minutes=2))

    def test_start_at_or_after_due_by_conflicts(self) -> None:
        self.add(make())
        with self.assertRaises(AssignmentConflict):
            self.manager.start("a1", DUE)
        self.assertEqual(self.state(), S.SCHEDULED)

    def test_start_before_start_after_is_allowed(self) -> None:
        self.add(make())
        self.manager.start("a1", T0 - timedelta(hours=2))
        self.assertEqual(self.state(), S.ACTIVE)

    def test_unknown_id(self) -> None:
        with self.assertRaises(AssignmentNotFound):
            self.manager.start("nope", T0)

    def test_transition_is_recorded_and_announced(self) -> None:
        self.add(make())
        now = T0 + timedelta(minutes=5)
        self.manager.start("a1", now)
        expected = Transition("a1", 1, S.SCHEDULED, S.ACTIVE, now, "student_start")
        self.assertEqual(self.store.transitions("a1"), [expected])
        self.assertEqual(self.seen, [expected])

    def test_failing_listener_does_not_break_the_change(self) -> None:
        def boom(_t: Transition) -> None:
            raise RuntimeError("listener bug")

        self.manager.on_transition(boom)
        self.add(make())
        with self.assertLogs("backend.parentsense.lifecycle", level="ERROR"):
            self.manager.start("a1", T0)
        self.assertEqual(self.state(), S.ACTIVE)
        self.assertEqual(len(self.store.transitions("a1")), 1)

    def test_list_returns_stored_items(self) -> None:
        self.add(make("a"), make("b"))
        self.assertEqual([a.assignment_id for a in self.manager.list()], ["a", "b"])


class AutoStart(LifecycleCase):
    def test_auto_start_needs_sync_and_presence(self) -> None:
        self.add(make("late", due_by=(DUE + timedelta(hours=1)).isoformat()), make("early"))
        now = T0 + timedelta(minutes=10)

        self.clock.set(False)
        self.assertEqual(self.manager.tick(now, make_input(present=True)), [])
        self.clock.set(True)
        self.assertEqual(self.manager.tick(now, make_input(present=False)), [])
        self.assertEqual(self.state("early"), S.SCHEDULED)

        out = self.manager.tick(now, make_input(present=True))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].assignment_id, "early")
        self.assertEqual(out[0].reason, "auto_start")
        self.assertEqual((out[0].from_state, out[0].to_state), (S.SCHEDULED, S.ACTIVE))
        self.assertEqual(self.state("late"), S.SCHEDULED)

    def test_auto_start_waits_for_start_after(self) -> None:
        self.add(make())
        self.assertEqual(self.manager.tick(T0 - timedelta(minutes=1), make_input(present=True)), [])

    def test_no_auto_start_while_another_is_active(self) -> None:
        self.add(make("a"), make("b"))
        self.manager.start("a", T0)
        self.assertEqual(self.manager.tick(T0 + timedelta(minutes=1), make_input(present=True)), [])

    def test_auto_start_can_be_disabled(self) -> None:
        manager = AssignmentManager(self.store, self.clock, auto_start=False)
        self.add(make())
        self.assertEqual(manager.tick(T0 + timedelta(minutes=1), make_input(present=True)), [])


class DueBy(LifecycleCase):
    def test_due_by_rules(self) -> None:
        self.add(
            make("study"),
            homework("hw"),
            homework("never"),
            make("never_study"),
        )
        self.manager.start("study", T0)
        self.manager.pause("study", T0 + timedelta(minutes=1))  # PAUSED study also finishes
        out = self.manager.tick(DUE, make_input(present=False))
        by_id = {t.assignment_id: t for t in out}
        self.assertEqual(by_id["study"].to_state, S.FINISHED)
        self.assertEqual(by_id["study"].reason, "due_by")
        self.assertEqual(by_id["hw"].to_state, S.OVERDUE)
        self.assertEqual(by_id["never"].to_state, S.OVERDUE)
        self.assertEqual(by_id["never_study"].to_state, S.OVERDUE)

    def test_active_homework_goes_overdue_and_study_block_finishes(self) -> None:
        self.add(make("study"), homework("hw", start_after=(T0 - timedelta(hours=1)).isoformat()))
        self.manager.start("hw", T0)
        out = self.manager.tick(DUE, make_input(present=False))
        self.assertEqual({t.assignment_id: t.to_state for t in out}, {"hw": S.OVERDUE, "study": S.OVERDUE})
        self.assertEqual(out[0].reason, "due_by")

    def test_active_study_block_finishes(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        out = self.manager.tick(DUE, make_input(present=True))
        self.assertEqual([(t.to_state, t.reason) for t in out], [(S.FINISHED, "due_by")])

    def test_nothing_before_due_by(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.assertEqual(self.manager.tick(DUE - timedelta(seconds=1), make_input(present=True)), [])

    def test_unsynced_clock_never_enforces_due_by(self) -> None:
        self.clock.set(False)
        self.add(make("a"), make("b"))
        self.manager.start("a", T0)
        self.assertEqual(self.manager.tick(DUE + timedelta(hours=5), make_input(present=True)), [])
        self.assertEqual(self.state("a"), S.ACTIVE)
        self.assertEqual(self.state("b"), S.SCHEDULED)

    def test_terminal_states_are_left_alone(self) -> None:
        self.add(make(state="CANCELLED"))
        self.assertEqual(self.manager.tick(DUE + timedelta(hours=5), make_input(present=True)), [])


class ClockArrival(LifecycleCase):
    synced = False

    def test_clock_sync_arrives_mid_window(self) -> None:
        self.add(make())
        self.manager.start("a1", T0 + timedelta(minutes=5))
        self.assertEqual(self.manager.tick(DUE, make_input(present=True)), [])
        self.assertEqual(self.state(), S.ACTIVE)
        self.clock.set(True)
        out = self.manager.tick(DUE + timedelta(minutes=1), make_input(present=True))
        self.assertEqual([(t.to_state, t.reason) for t in out], [(S.FINISHED, "due_by")])
        self.assertIs(self.manager.clock_unsynced("a1"), True)
        assert out[0].summary is not None
        self.assertIs(out[0].summary.clock_unsynced, True)

    def test_flag_is_set_by_an_unsynced_tick_after_a_synced_start(self) -> None:
        self.clock.set(True)
        self.add(make())
        self.manager.start("a1", T0)
        self.assertIs(self.manager.clock_unsynced("a1"), False)
        self.clock.set(False)
        self.manager.tick(T0 + timedelta(minutes=10), make_input(present=True))
        self.assertIs(self.manager.clock_unsynced("a1"), True)

    def test_flag_resets_on_a_new_attempt(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.start("a1", T0)
        self.assertIs(self.manager.clock_unsynced("a1"), True)
        self.clock.set(True)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=20))
        self.manager.handin_recorded("a1", T0 + timedelta(minutes=21))
        self.manager.apply_decision(
            "a1", Decision(action="REDO", due_by=DUE + timedelta(hours=2)), T0 + timedelta(minutes=22)
        )
        self.manager.start("a1", T0 + timedelta(minutes=23))
        self.assertIs(self.manager.clock_unsynced("a1"), False)

    def test_unknown_id(self) -> None:
        with self.assertRaises(AssignmentNotFound):
            self.manager.clock_unsynced("nope")

    def test_listener_sees_the_new_attempts_flag_at_start(self) -> None:
        reads: list[tuple[str, bool]] = []

        def peek(t: Transition) -> None:
            reads.append((t.reason, self.manager.clock_unsynced(t.assignment_id)))

        self.manager.on_transition(peek)
        self.add(homework())
        self.manager.start("a1", T0)  # unsynced manual start
        self.clock.set(True)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=20))
        self.manager.handin_recorded("a1", T0 + timedelta(minutes=21))
        self.manager.apply_decision(
            "a1", Decision(action="REDO", due_by=DUE + timedelta(hours=2)), T0 + timedelta(minutes=22)
        )
        # the REDO dropped the old attempt's flag before listeners ran, and it stays dropped
        self.assertEqual(reads[-1], ("guardian_redo", False))
        self.assertIs(self.manager.clock_unsynced("a1"), False)
        self.manager.start("a1", T0 + timedelta(minutes=23))  # synced start after the REDO
        self.assertEqual(reads[0], ("student_start", True))
        self.assertEqual(reads[-1], ("student_start", False))


class PauseAndFinish(LifecycleCase):
    def test_pause_and_resume(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.manager.pause("a1", T0 + timedelta(minutes=1))
        self.assertEqual(self.state(), S.PAUSED)
        self.manager.resume("a1", T0 + timedelta(minutes=2))
        self.assertEqual(self.state(), S.ACTIVE)
        self.assertEqual(
            [t.reason for t in self.store.transitions("a1")],
            ["student_start", "student_pause", "student_resume"],
        )

    def test_resume_when_not_paused_conflicts(self) -> None:
        self.add(make())
        with self.assertRaises(AssignmentConflict):
            self.manager.resume("a1", T0)

    def test_finish_study_block(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        self.manager.finish("a1", T0 + timedelta(minutes=30))
        self.assertEqual(self.state(), S.FINISHED)
        self.assertEqual(self.seen[-1].reason, "student_finish")

    def test_finish_only_study_block(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        with self.assertRaises(AssignmentConflict):
            self.manager.finish("a1", T0 + timedelta(minutes=30))
        self.assertEqual(self.state(), S.ACTIVE)

    def test_cancel(self) -> None:
        self.add(make("a"), make("b", state="ACCEPTED"))
        self.manager.start("a", T0)
        self.manager.cancel("a", T0 + timedelta(minutes=1))
        self.assertEqual(self.state("a"), S.CANCELLED)
        self.assertEqual(self.seen[-1].reason, "guardian_cancel")
        with self.assertRaises(AssignmentConflict):
            self.manager.cancel("b", T0)

    def test_mark_seen_sets_once_without_a_transition(self) -> None:
        self.add(make())
        self.manager.mark_seen("a1", T0)
        self.manager.mark_seen("a1", T0 + timedelta(hours=1))
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.seen_at, T0)
        self.assertEqual(self.store.transitions("a1"), [])


class Handin(LifecycleCase):
    def test_late_handin_window(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.tick(DUE, make_input(present=False))
        self.assertEqual(self.state(), S.OVERDUE)
        self.manager.begin_handin("a1", DUE + timedelta(hours=23))
        self.assertEqual(self.state(), S.HANDIN_PENDING)

    def test_late_handin_after_window_raises(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.tick(DUE, make_input(present=False))
        with self.assertRaises(AssignmentConflict):
            self.manager.begin_handin("a1", DUE + timedelta(hours=25))
        self.assertEqual(self.state(), S.OVERDUE)

    def test_late_handin_exactly_at_the_limit(self) -> None:
        self.add(homework(allow_late=True))
        self.manager.tick(DUE, make_input(present=False))
        self.manager.begin_handin("a1", DUE + LATE_WINDOW)
        self.assertEqual(self.state(), S.HANDIN_PENDING)

    def test_overdue_without_allow_late_cannot_hand_in(self) -> None:
        self.add(homework())
        self.manager.tick(DUE, make_input(present=False))
        with self.assertRaises(AssignmentConflict):
            self.manager.begin_handin("a1", DUE + timedelta(hours=1))

    def test_study_block_has_no_handin(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        with self.assertRaises(AssignmentConflict):
            self.manager.begin_handin("a1", T0 + timedelta(minutes=5))

    def test_handin_from_active_and_paused(self) -> None:
        self.add(homework("a"), homework("b"))
        self.manager.start("a", T0)
        self.manager.begin_handin("a", T0 + timedelta(minutes=5))
        self.assertEqual(self.state("a"), S.HANDIN_PENDING)
        self.manager.start("b", T0 + timedelta(minutes=6))
        self.manager.pause("b", T0 + timedelta(minutes=7))
        self.manager.begin_handin("b", T0 + timedelta(minutes=8))
        self.assertEqual(self.state("b"), S.HANDIN_PENDING)

    def test_cancel_handin_returns_to_active(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=5))
        self.manager.cancel_handin("a1", T0 + timedelta(minutes=6))
        self.assertEqual(self.state(), S.ACTIVE)

    def test_cancel_handin_conflicts_if_another_is_running(self) -> None:
        self.add(homework("a"), homework("b"))
        self.manager.start("a", T0)
        self.manager.begin_handin("a", T0 + timedelta(minutes=5))
        self.manager.start("b", T0 + timedelta(minutes=6))
        with self.assertRaises(AssignmentConflict):
            self.manager.cancel_handin("a", T0 + timedelta(minutes=7))
        self.assertEqual(self.state("a"), S.HANDIN_PENDING)

    def test_handin_recorded_submits(self) -> None:
        self.add(homework())
        self.manager.start("a1", T0)
        self.manager.begin_handin("a1", T0 + timedelta(minutes=5))
        self.manager.handin_recorded("a1", T0 + timedelta(minutes=6))
        self.assertEqual(self.state(), S.SUBMITTED)
        self.assertEqual(self.seen[-1].reason, "handin_recorded")


class Decisions(LifecycleCase):
    def submitted(self) -> None:
        self.add(homework(state="SUBMITTED"))

    def test_redo_new_attempt(self) -> None:
        self.submitted()
        new_due = DUE + timedelta(days=1)
        now = DUE + timedelta(hours=2)
        self.manager.apply_decision("a1", Decision(action="REDO", due_by=new_due, note="redo"), now)
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.state, S.SCHEDULED)
        self.assertEqual(got.redo_count, 1)
        self.assertEqual(got.attempt, 2)
        self.assertEqual(got.due_by, new_due)
        last = self.store.transitions("a1")[-1]
        self.assertEqual((last.attempt, last.reason), (2, "guardian_redo"))

    def test_accept(self) -> None:
        self.submitted()
        self.manager.apply_decision("a1", Decision(action="ACCEPT"), DUE)
        self.assertEqual(self.state(), S.ACCEPTED)
        last = self.store.transitions("a1")[-1]
        self.assertEqual((last.attempt, last.reason), (1, "guardian_accept"))

    def test_redo_due_by_before_start_after_conflicts(self) -> None:
        self.submitted()
        with self.assertRaises(AssignmentConflict):
            self.manager.apply_decision("a1", Decision(action="REDO", due_by=T0 - timedelta(hours=1)), DUE)
        self.assertEqual(self.state(), S.SUBMITTED)

    def test_redo_without_due_by_conflicts(self) -> None:
        self.submitted()
        bad = Decision.model_construct(action="REDO", due_by=None, note=None)
        with self.assertRaises(AssignmentConflict):
            self.manager.apply_decision("a1", bad, DUE)

    def test_decision_needs_a_submission(self) -> None:
        self.add(homework())
        with self.assertRaises(AssignmentConflict):
            self.manager.apply_decision("a1", Decision(action="ACCEPT"), DUE)


class CloudEdits(LifecycleCase):
    def test_cloud_edit_keeps_running_start(self) -> None:
        self.add(make())
        self.manager.start("a1", T0 + timedelta(minutes=5))
        edited = make(
            title="Renamed",
            start_after=(T0 + timedelta(minutes=30)).isoformat(),
            due_by=(DUE + timedelta(hours=1)).isoformat(),
        )
        self.manager.upsert_from_cloud(edited)
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.state, S.ACTIVE)
        self.assertEqual(got.start_after, T0)
        self.assertEqual(got.title, "Renamed")
        self.assertEqual(got.due_by, DUE + timedelta(hours=1))

    def test_cloud_edit_keeps_local_progress(self) -> None:
        self.add(homework(state="SUBMITTED", redo_count=2, seen_at=T0.isoformat()))
        self.manager.upsert_from_cloud(homework(state="SCHEDULED", redo_count=0, title="Cloud title"))
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual((got.state, got.redo_count, got.seen_at), (S.SUBMITTED, 2, T0))
        self.assertEqual(got.title, "Cloud title")

    def test_scheduled_item_takes_the_new_start(self) -> None:
        self.add(make())
        new_start = T0 + timedelta(minutes=10)
        self.manager.upsert_from_cloud(make(start_after=new_start.isoformat()))
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.start_after, new_start)

    def test_new_item_is_stored(self) -> None:
        self.manager.upsert_from_cloud(make("fresh"))
        self.assertEqual(self.state("fresh"), S.SCHEDULED)

    def test_edit_that_breaks_the_window_conflicts(self) -> None:
        self.add(make())
        self.manager.start("a1", T0)
        with self.assertRaises(AssignmentConflict):
            earlier = make(
                start_after=(T0 - timedelta(hours=2)).isoformat(),
                due_by=(T0 - timedelta(hours=1)).isoformat(),
            )
            self.manager.upsert_from_cloud(earlier)
        got = self.store.get("a1")
        assert got is not None
        self.assertEqual(got.due_by, DUE)

    def test_cloud_edit_does_not_record_a_transition(self) -> None:
        self.add(make())
        self.manager.upsert_from_cloud(make(title="x"))
        self.assertEqual(self.store.transitions("a1"), [])


class Clocks(unittest.TestCase):
    def test_fixed(self) -> None:
        self.assertTrue(FixedClock(True).synced())
        clock = FixedClock(False)
        self.assertFalse(clock.synced())
        clock.set(True)
        self.assertTrue(clock.synced())

    def test_env_assume_synced(self) -> None:
        for value in ("true", "1", "yes", "TRUE"):
            with mock.patch.dict(os.environ, {"PARENTSENSE_ASSUME_CLOCK_SYNCED": value}):
                clock = clock_from_env()
                self.assertIsInstance(clock, FixedClock)
                self.assertTrue(clock.synced())

    def test_env_default_is_timedatectl(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PARENTSENSE_ASSUME_CLOCK_SYNCED", None)
            self.assertIsInstance(clock_from_env(), TimedatectlClock)
        with mock.patch.dict(os.environ, {"PARENTSENSE_ASSUME_CLOCK_SYNCED": "no"}):
            self.assertIsInstance(clock_from_env(), TimedatectlClock)

    def run_result(self, stdout: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout, stderr="")

    def test_timedatectl_yes_and_no(self) -> None:
        with mock.patch("backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")) as run:
            self.assertTrue(TimedatectlClock().synced())
            self.assertEqual(
                run.call_args.args[0], ["timedatectl", "show", "-p", "NTPSynchronized", "--value"]
            )
            self.assertEqual(run.call_args.kwargs["timeout"], 2)
        with mock.patch("backend.parentsense.clock.subprocess.run", return_value=self.run_result("no\n")):
            self.assertFalse(TimedatectlClock().synced())

    def test_timedatectl_errors_mean_unsynced(self) -> None:
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("timedatectl", 2), OSError("x")):
            with mock.patch("backend.parentsense.clock.subprocess.run", side_effect=error):
                self.assertFalse(TimedatectlClock().synced())

    def test_timedatectl_caches_for_30_seconds(self) -> None:
        with (
            mock.patch("backend.parentsense.clock.time.monotonic") as monotonic,
            mock.patch(
                "backend.parentsense.clock.subprocess.run", return_value=self.run_result("yes\n")
            ) as run,
        ):
            clock = TimedatectlClock()
            monotonic.return_value = 100.0
            self.assertTrue(clock.synced())
            monotonic.return_value = 129.0
            self.assertTrue(clock.synced())
            self.assertEqual(run.call_count, 1)
            monotonic.return_value = 131.0
            run.return_value = self.run_result("no\n")
            self.assertFalse(clock.synced())
            self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
