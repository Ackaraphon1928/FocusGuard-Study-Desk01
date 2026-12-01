import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast

from backend.models import RuntimeState
from backend.parentsense.inputs import LedgerInput, ledger_input_from_state
from backend.parentsense.ledger import EvidenceLedger
from backend.parentsense.types import snapshot_from_json, snapshot_to_json
from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import LedgerCategory, UnverifiedReason

T0 = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
C = LedgerCategory
R = UnverifiedReason
ACTIVE = AssignmentState.ACTIVE


def at(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


BASE_INPUT = LedgerInput(
    present=True,
    posture="GOOD",
    camera_moving=False,
    camera_dark=False,
    person_seen=True,
    chair_occupied=None,
    vision_available=True,
    on_break=False,
)


def make_input(**overrides: object) -> LedgerInput:
    return replace(BASE_INPUT, **overrides)


def verdict(label: ActivityLabel, second: int, reason: UnverifiedReason | None = None) -> Verdict:
    return Verdict(
        check_id=f"c{second}",
        label=label,
        confidence=0.9,
        tier=1,
        trigger=CheckTrigger.T1,
        captured_at=at(second),
        reason=reason,
    )


def fresh() -> EvidenceLedger:
    return EvidenceLedger("a1", 1, T0)


def feed(ledger: EvidenceLedger, start: int, count: int, inp: LedgerInput | None = None) -> None:
    for i in range(start, start + count):
        ledger.add_second(at(i), inp or make_input(), ACTIVE)


class Categories(unittest.TestCase):
    def test_categories(self) -> None:
        ledger = fresh()
        got = [
            ledger.add_second(at(0), make_input(), AssignmentState.PAUSED),
            ledger.add_second(at(1), make_input(present=False), ACTIVE),
            ledger.add_second(at(2), make_input(on_break=True), ACTIVE),
            ledger.add_second(at(3), make_input(), ACTIVE),
            ledger.add_second(at(4), make_input(camera_moving=True, posture="UNKNOWN"), ACTIVE),
            ledger.add_second(at(5), make_input(chair_occupied=True, person_seen=False), ACTIVE),
            ledger.add_second(at(6), make_input(posture="UNKNOWN"), ACTIVE),
        ]
        self.assertEqual(
            got,
            [
                (C.paused, None),
                (C.break_, None),
                (C.break_, None),
                (C.unverified, R.no_check),
                (C.unverified, R.camera_moving),
                (C.unverified, R.no_person_seen),
                (C.unverified, R.model_unknown),
            ],
        )

    def test_vacant_chair_with_a_camera_person_is_unverified_not_a_break(self) -> None:
        ledger = fresh()
        disagree = make_input(present=False, seat_vacant=True, person_seen=True)
        agree = make_input(present=False, seat_vacant=True, person_seen=False)
        self.assertEqual(ledger.add_second(at(0), disagree, ACTIVE), (C.unverified, R.chair_unavailable))
        self.assertEqual(ledger.add_second(at(1), agree, ACTIVE), (C.break_, None))
        # An unknown occupancy with no person is still a break (nothing contradicts it).
        self.assertEqual(ledger.add_second(at(2), make_input(present=False, person_seen=False), ACTIVE), (C.break_, None))
        # A student on break stays on break whatever the camera sees.
        self.assertEqual(ledger.add_second(at(3), replace(disagree, on_break=True), ACTIVE), (C.break_, None))

    def test_vacant_chair_with_a_camera_person_closes_the_span(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 10)
        ledger.add_second(at(10), make_input(present=False, seat_vacant=True, person_seen=True), ACTIVE)
        feed(ledger, 11, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 21))
        totals = ledger.totals()
        self.assertEqual(totals.seconds[C.on_task], 0)
        self.assertEqual(totals.seconds[C.break_], 0)
        self.assertEqual(totals.unverified_by_reason[R.chair_unavailable], 1)

    def test_reason_priority_after_camera_moving(self) -> None:
        ledger = fresh()
        dark = make_input(camera_dark=True, chair_occupied=True, person_seen=False)
        self.assertEqual(ledger.add_second(at(0), dark, ACTIVE), (C.unverified, R.camera_dark))

    def test_vision_unavailable_is_sensors_stale_not_vision_reasons(self) -> None:
        ledger = fresh()
        stale = make_input(vision_available=False, chair_occupied=True, person_seen=False, posture="UNKNOWN")
        self.assertEqual(ledger.add_second(at(0), stale, ACTIVE), (C.unverified, R.sensors_stale))

    def test_unknown_posture_while_moving_is_camera_moving(self) -> None:
        ledger = fresh()
        inp = make_input(posture="UNKNOWN", camera_moving=True)
        self.assertEqual(ledger.add_second(at(0), inp, ACTIVE), (C.unverified, R.camera_moving))

    def test_totals_cover_every_category(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 3)
        totals = ledger.totals()
        self.assertEqual(set(totals.seconds), set(C))
        self.assertEqual(totals.seconds[C.unverified], 3)
        self.assertEqual(totals.unverified_by_reason[R.no_check], 3)
        self.assertEqual(totals.present_seconds, 3)


class Bracketing(unittest.TestCase):
    def test_bracketing_same_label(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 60)
        self.assertEqual(ledger.provisional_seconds(), 60)
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 60))
        self.assertEqual(ledger.totals().seconds[C.on_task], 60)
        self.assertEqual(ledger.provisional_seconds(), 0)
        self.assertEqual(ledger.totals().seconds[C.unverified], 0)

    def test_every_verdict_opens_a_new_span(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 60)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 60))
        feed(ledger, 60, 60)
        self.assertEqual(ledger.provisional_seconds(), 60)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 120))
        self.assertEqual(ledger.totals().seconds[C.on_task], 120)

    def test_bracketing_breaks(self) -> None:
        # a different label leaves the span unverified
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 60)
        ledger.record_verdict(verdict(ActivityLabel.PHONE_IN_USE, 60))
        self.assertEqual(ledger.totals().unverified_by_reason[R.no_check], 60)
        self.assertEqual(ledger.totals().seconds[C.off_task], 0)
        # a gap over 120 s leaves it unverified
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 130)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 130))
        self.assertEqual(ledger.totals().unverified_by_reason[R.no_check], 130)
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)
        # a NO_PERSON second in between leaves it unverified
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 30)
        ledger.add_second(at(30), make_input(posture="NO_PERSON", person_seen=False), ACTIVE)
        feed(ledger, 31, 29)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 60))
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)
        self.assertEqual(ledger.provisional_seconds(), 0)

    def test_gap_of_exactly_the_maximum_still_brackets(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.READING, 0))
        feed(ledger, 0, 120)
        ledger.record_verdict(verdict(ActivityLabel.READING, 120))
        self.assertEqual(ledger.totals().seconds[C.on_task], 120)

    def test_break_unknown_and_paused_seconds_close_the_span(self) -> None:
        for closing in (
            (make_input(on_break=True), ACTIVE),
            (make_input(present=False), ACTIVE),
            (make_input(posture="UNKNOWN"), ACTIVE),
            (make_input(), AssignmentState.PAUSED),
        ):
            with self.subTest(closing=closing):
                ledger = fresh()
                ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
                feed(ledger, 0, 10)
                ledger.add_second(at(10), closing[0], closing[1])
                feed(ledger, 11, 10)
                ledger.record_verdict(verdict(ActivityLabel.WRITING, 21))
                self.assertEqual(ledger.totals().seconds[C.on_task], 0)

    def test_offline_closes_the_span(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 10)
        ledger.add_offline(at(10), 30)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 40))
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)
        self.assertEqual(ledger.totals().seconds[C.offline], 30)

    def test_screen_never_verified(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.SCREEN_WORK, 0))
        feed(ledger, 0, 30)
        ledger.record_verdict(verdict(ActivityLabel.SCREEN_WORK, 30))
        totals = ledger.totals()
        self.assertEqual(totals.seconds[C.screen], 30)
        self.assertEqual(totals.seconds[C.on_task], 0)

    def test_unclear_bracket_uses_the_verdicts_reason(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.UNCLEAR, 0, R.ai_unavailable))
        feed(ledger, 0, 20)
        ledger.record_verdict(verdict(ActivityLabel.UNCLEAR, 20, R.ai_unavailable))
        totals = ledger.totals()
        self.assertEqual(totals.unverified_by_reason[R.ai_unavailable], 20)
        self.assertEqual(totals.unverified_by_reason[R.no_check], 0)

    def test_other_reasons_stay_unverified_inside_a_bracket(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 10)
        feed(ledger, 10, 5, make_input(camera_dark=True))
        feed(ledger, 15, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 25))
        totals = ledger.totals()
        self.assertEqual(totals.seconds[C.on_task], 20)
        self.assertEqual(totals.unverified_by_reason[R.camera_dark], 5)
        self.assertEqual([(r.category, r.seconds) for r in ledger.runs()],
                         [(C.on_task, 10), (C.unverified, 5), (C.on_task, 10)])

    def test_span_expires_after_the_gap(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 122)
        self.assertEqual(ledger.provisional_seconds(), 0)

    def test_stale_verdict_does_not_rewind_the_span(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 30)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 20))
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 10))
        feed(ledger, 30, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 40))
        self.assertEqual(ledger.totals().seconds[C.on_task], 20)

    def test_writing_and_reading_bracket_together_as_on_task(self) -> None:
        for first, second in (
            (ActivityLabel.WRITING, ActivityLabel.READING),
            (ActivityLabel.READING, ActivityLabel.WRITING),
        ):
            with self.subTest(first=first, second=second):
                ledger = fresh()
                ledger.record_verdict(verdict(first, 0))
                feed(ledger, 0, 45)
                ledger.record_verdict(verdict(second, 45))
                self.assertEqual(ledger.totals().seconds[C.on_task], 45)
                self.assertEqual(ledger.totals().seconds[C.unverified], 0)

    def test_different_off_task_labels_do_not_bracket(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.PHONE_IN_USE, 0))
        feed(ledger, 0, 45)
        ledger.record_verdict(verdict(ActivityLabel.HEAD_DOWN, 45))
        self.assertEqual(ledger.totals().seconds[C.off_task], 0)
        self.assertEqual(ledger.totals().unverified_by_reason[R.no_check], 45)

    def test_live_status_at_reflects_fresh_verdict_and_expires_after_120s(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 122)
        self.assertEqual(ledger.live_status_at(at(60)), (C.on_task, None, at(0)))
        self.assertEqual(ledger.live_status_at(at(120)), (C.on_task, None, at(0)))
        self.assertEqual(ledger.live_status_at(at(121)), (C.unverified, R.no_check, at(0)))
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)

    def test_live_status_at_merges_with_previous_run_and_preserves_unclear_reason_across_restore(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 30)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 30))
        feed(ledger, 30, 10)
        self.assertEqual(ledger.live_status_at(at(40)), (C.on_task, None, at(0)))

        unclear_ledger = fresh()
        unclear_ledger.record_verdict(verdict(ActivityLabel.UNCLEAR, 0, R.ai_unavailable))
        feed(unclear_ledger, 0, 10)
        restored = EvidenceLedger.restore(snapshot_from_json(snapshot_to_json(unclear_ledger.snapshot())))
        self.assertEqual(restored.live_status_at(at(10)), (C.unverified, R.ai_unavailable, at(0)))


class CaptureOrder(unittest.TestCase):
    """Bracketing follows each verdict's capture time, not when it arrives (R24)."""

    def test_late_verdict_inside_the_gap_still_brackets(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 126)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 100))
        self.assertEqual(ledger.totals().seconds[C.on_task], 100)
        self.assertEqual(ledger.provisional_seconds(), 26)  # 100..125 wait for the next verdict

    def test_late_verdict_captured_before_a_later_closing_second_brackets(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 50)
        ledger.add_second(at(50), make_input(posture="NO_PERSON", person_seen=False), ACTIVE)
        feed(ledger, 51, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 40))
        self.assertEqual(ledger.totals().seconds[C.on_task], 40)
        # the new span opens at 40 but a closing second (50) already lies after it
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 61))
        self.assertEqual(ledger.totals().seconds[C.on_task], 40)

    def test_verdict_captured_after_a_closing_second_does_not_bracket_across_it(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 50)
        ledger.add_second(at(50), make_input(on_break=True), ACTIVE)
        feed(ledger, 51, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 55))
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)

    def test_verdict_older_than_the_open_span_is_ignored(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 30)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 20))
        with self.assertLogs("backend.parentsense.ledger", level="DEBUG"):
            ledger.record_verdict(verdict(ActivityLabel.READING, 5))
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 30))
        self.assertEqual(ledger.totals().seconds[C.on_task], 10)

    def test_verdict_beyond_the_newest_second_opens_at_its_own_time(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 5)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 10))
        feed(ledger, 5, 10)  # seconds 5..9 fall outside any span
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 15))
        self.assertEqual(ledger.totals().seconds[C.on_task], 5)  # only 10..14

    def test_restored_ledger_brackets_exactly_like_the_original(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 50)
        ledger.add_second(at(50), make_input(posture="NO_PERSON", person_seen=False), ACTIVE)
        feed(ledger, 51, 10)
        restored = EvidenceLedger.restore(snapshot_from_json(snapshot_to_json(ledger.snapshot())))
        for each in (ledger, restored):
            each.record_verdict(verdict(ActivityLabel.WRITING, 40))  # late, a close lies after it
            feed(each, 61, 10)
            each.record_verdict(verdict(ActivityLabel.WRITING, 71))
        self.assertEqual(ledger.totals().seconds[C.on_task], 0)
        self.assertEqual(restored.totals(), ledger.totals())
        self.assertEqual(restored.runs(), ledger.runs())

    def test_restored_ledger_brackets_positively_like_the_original(self) -> None:
        ledger = fresh()
        ledger.add_second(at(0), make_input(on_break=True), ACTIVE)  # a close before the span
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 1))
        feed(ledger, 1, 59)
        ledger.add_second(at(60), make_input(posture="UNKNOWN"), ACTIVE)  # a close after it
        feed(ledger, 61, 10)
        restored = EvidenceLedger.restore(snapshot_from_json(snapshot_to_json(ledger.snapshot())))
        for each in (ledger, restored):
            each.record_verdict(verdict(ActivityLabel.WRITING, 40))  # late, ahead of the close at 60
        self.assertEqual(ledger.totals().seconds[C.on_task], 39)  # 1..39
        self.assertEqual(restored.totals(), ledger.totals())
        self.assertEqual(restored.runs(), ledger.runs())
        for each in (ledger, restored):
            each.record_verdict(verdict(ActivityLabel.WRITING, 71))  # the span at 40 is dead
        self.assertEqual(restored.totals(), ledger.totals())
        self.assertEqual(ledger.totals().seconds[C.on_task], 39)

    def test_a_long_closing_stretch_is_one_interval(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 7200, make_input(posture="UNKNOWN"))
        snap = ledger.snapshot()
        self.assertEqual(snap.closing_intervals, ((at(0), at(7199)),))
        self.assertLess(len(snapshot_to_json(snap)), 2048)

    def test_closing_intervals_merge_and_stay_disjoint(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))  # an open span keeps every interval
        for second in (10, 12, 11, 30, 5):
            ledger.add_second(at(second), make_input(on_break=True), ACTIVE)
        ledger.add_offline(at(13), 4)  # 13..16 touches 12 and leaves 30 alone
        got = [(a, b) for a, b in ledger.snapshot().closing_intervals]
        self.assertEqual(got, [(at(5), at(5)), (at(10), at(16)), (at(30), at(30))])

    def test_old_checkpoints_with_one_entry_per_second_still_load(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 3)
        old = json.loads(snapshot_to_json(ledger.snapshot()))
        del old["closing_intervals"]
        old["closing_seconds"] = [at(s).isoformat() for s in (1, 2, 3, 9)]
        old["pending"] = {"since": at(0).isoformat(), "label": ActivityLabel.WRITING.value}
        restored = EvidenceLedger.restore(snapshot_from_json(json.dumps(old)))
        self.assertEqual(restored.snapshot().closing_intervals, ((at(1), at(3)), (at(9), at(9))))

    def test_restored_ledger_keeps_a_custom_gap_and_offline_closes(self) -> None:
        ledger = EvidenceLedger("a1", 1, T0, bracket_max_gap_s=30)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 10)
        ledger.add_offline(at(10), 5)
        restored = EvidenceLedger.restore(snapshot_from_json(snapshot_to_json(ledger.snapshot())))
        feed(restored, 15, 10)
        restored.record_verdict(verdict(ActivityLabel.WRITING, 25))
        self.assertEqual(restored.totals().seconds[C.on_task], 0)  # the offline run closes it
        fast = EvidenceLedger.restore(snapshot_from_json(snapshot_to_json(EvidenceLedger("a", 1, T0, bracket_max_gap_s=30).snapshot())))
        fast.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(fast, 0, 40)
        fast.record_verdict(verdict(ActivityLabel.WRITING, 40))
        self.assertEqual(fast.totals().seconds[C.on_task], 0)  # 40 s > the restored 30 s gap

    def test_snapshot_json_round_trip_covers_the_new_fields(self) -> None:
        ledger = EvidenceLedger("a1", 2, T0, bracket_max_gap_s=45.5)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 5)
        ledger.add_second(at(5), make_input(on_break=True), ACTIVE)
        ledger.record_lock_violation(at(30))
        ledger.record_lock_violation(at(31))
        snap = ledger.snapshot()
        self.assertEqual(snap.closing_intervals, ((at(5), at(5)),))
        self.assertEqual(snap.unconsumed_violations, (at(30), at(31)))
        self.assertEqual(snap.horizon, at(5))
        self.assertEqual(snapshot_from_json(snapshot_to_json(snap)), snap)
        self.assertEqual(snapshot_from_json(snapshot_to_json(snap)).unconsumed_violations, (at(30), at(31)))
        self.assertEqual(snap.bracket_max_gap_s, 45.5)

    def test_the_horizon_is_stored_not_rebuilt_from_the_runs(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 5)
        ledger.add_offline(at(5), 10)
        snap = snapshot_from_json(snapshot_to_json(ledger.snapshot()))
        self.assertEqual(snap.horizon, at(14))
        self.assertEqual(EvidenceLedger.restore(snap).horizon, at(14))
        old = json.loads(snapshot_to_json(ledger.snapshot()))
        del old["horizon"]  # checkpoints made before it existed
        legacy = snapshot_from_json(json.dumps(old))
        self.assertIsNone(legacy.horizon)
        self.assertEqual(EvidenceLedger.restore(legacy).horizon, at(14))  # rebuilt from the runs
        self.assertIsNone(fresh().horizon)

    def test_with_no_span_open_only_the_newest_closing_interval_is_kept(self) -> None:
        ledger = fresh()
        for i in range(7200):  # 2 h of a flickering person: a closing second every other second
            ledger.add_second(at(i), make_input(posture="NO_PERSON" if i % 2 else "GOOD"), ACTIVE)
        snap = ledger.snapshot()
        self.assertEqual(snap.closing_intervals, ((at(7199), at(7199)),))
        self.assertLess(len(snapshot_to_json(snap)), 2048)

    def test_trimming_the_closing_intervals_does_not_change_bracketing(self) -> None:
        for trimmed in (False, True):
            ledger = fresh()
            if not trimmed:
                ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))  # an open span keeps them all
            for i in range(30):
                ledger.add_second(at(i), make_input(posture="NO_PERSON" if i % 3 == 0 else "GOOD"), ACTIVE)
            ledger.record_verdict(verdict(ActivityLabel.WRITING, 5))  # a close (6) lies after it
            self.assertEqual(ledger.snapshot().pending, None)  # so no span opens, trimmed or not
            ledger.record_verdict(verdict(ActivityLabel.WRITING, 40))  # beyond every close: opens
            self.assertIsNotNone(ledger.snapshot().pending)


class LockViolations(unittest.TestCase):
    def test_lock_violation_reason_wins(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 3)
        ledger.record_lock_violation(at(3))
        inp = make_input(camera_moving=True, posture="UNKNOWN")
        self.assertEqual(ledger.add_second(at(3), inp, ACTIVE), (C.unverified, R.lock_violation))

    def test_each_violation_is_consumed_once(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 3)
        ledger.record_lock_violation(at(3))
        ledger.record_lock_violation(at(4))
        got = [ledger.add_second(at(i), make_input(), ACTIVE) for i in (3, 4, 5)]
        self.assertEqual([r for _, r in got], [R.lock_violation, R.lock_violation, R.no_check])
        self.assertEqual(ledger.snapshot().lock_violations, 2)

    def test_violation_in_a_paused_second_is_consumed_but_not_classified(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 2)
        ledger.record_lock_violation(at(2))
        self.assertEqual(ledger.add_second(at(2), make_input(), AssignmentState.PAUSED), (C.paused, None))
        self.assertEqual(ledger.add_second(at(3), make_input(), ACTIVE), (C.unverified, R.no_check))
        self.assertEqual(ledger.snapshot().lock_violations, 1)


class Runs(unittest.TestCase):
    def test_runs_merge(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 10)
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 10))
        feed(ledger, 10, 5, make_input(on_break=True))
        runs = ledger.runs()
        self.assertEqual([(r.category, r.seconds) for r in runs], [(C.on_task, 10), (C.break_, 5)])
        self.assertEqual(runs[0].start, T0)
        self.assertEqual(runs[1].start, at(10))

    def test_gap_between_seconds_splits_runs(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 2)
        feed(ledger, 5, 2)
        self.assertEqual([r.seconds for r in ledger.runs()], [2, 2])

    def test_add_offline_makes_one_run(self) -> None:
        ledger = fresh()
        feed(ledger, 0, 5)
        ledger.add_offline(at(5), 100)
        ledger.add_offline(at(200), 0)
        self.assertEqual([(r.category, r.seconds) for r in ledger.runs()], [(C.unverified, 5), (C.offline, 100)])

    def test_snapshot_round_trip_keeps_the_open_span(self) -> None:
        ledger = fresh()
        ledger.record_verdict(verdict(ActivityLabel.WRITING, 0))
        feed(ledger, 0, 30)
        ledger.record_lock_violation(at(70))
        restored = EvidenceLedger.restore(ledger.snapshot())
        self.assertEqual(restored.runs(), ledger.runs())
        self.assertEqual(restored.provisional_seconds(), 30)
        feed(restored, 30, 30)
        restored.record_verdict(verdict(ActivityLabel.WRITING, 60))
        self.assertEqual(restored.totals().seconds[C.on_task], 60)
        self.assertEqual(restored.snapshot().lock_violations, 1)


def state(**sections: object) -> RuntimeState:
    base: dict[str, object] = {
        "sensors": {"occupied": 1, "person_detected": True, "posture": "GOOD", "vision_available": True},
        "session": {"state": "ACTIVE"},
        "vision_runtime": {"cameraMoving": False},
        "chair": {"status": "disabled", "last_fact": None},
    }
    base.update(sections)
    return cast(RuntimeState, base)


class Adapter(unittest.TestCase):
    def test_present_from_occupancy(self) -> None:
        self.assertTrue(ledger_input_from_state(state()).present)
        gone = state(sensors={"occupied": 0, "person_detected": True, "posture": "GOOD", "vision_available": True})
        self.assertFalse(ledger_input_from_state(gone).present)

    def test_seat_vacant_is_an_occupancy_of_exactly_zero(self) -> None:
        def sensors(occupied: object) -> RuntimeState:
            return state(sensors={"occupied": occupied, "person_detected": True, "posture": "GOOD", "vision_available": True})

        # Held while the chair link is reconnecting: chair_occupied is None but the seat is still vacant.
        reconnecting = state(
            sensors={"occupied": 0, "person_detected": True, "posture": "GOOD", "vision_available": True},
            chair={"status": "connecting", "last_fact": None},
        )
        inp = ledger_input_from_state(reconnecting)
        self.assertEqual((inp.seat_vacant, inp.chair_occupied, inp.person_seen, inp.present), (True, None, True, False))
        self.assertFalse(ledger_input_from_state(sensors(1)).seat_vacant)
        self.assertFalse(ledger_input_from_state(sensors(None)).seat_vacant)

    def test_present_falls_back_to_a_detected_person_when_occupancy_is_unknown(self) -> None:
        seen = state(sensors={"occupied": None, "person_detected": True, "posture": "GOOD", "vision_available": True})
        unseen = state(sensors={"occupied": None, "person_detected": None, "posture": "UNKNOWN", "vision_available": False})
        self.assertTrue(ledger_input_from_state(seen).present)
        self.assertFalse(ledger_input_from_state(unseen).present)

    def test_vision_and_camera_flags(self) -> None:
        inp = ledger_input_from_state(
            state(
                sensors={"occupied": 1, "person_detected": False, "posture": "UNKNOWN", "vision_available": None},
                vision_runtime={"cameraMoving": True},
            ),
            camera_dark=True,
        )
        self.assertEqual((inp.vision_available, inp.camera_moving, inp.camera_dark), (False, True, True))
        self.assertEqual((inp.person_seen, inp.posture), (False, "UNKNOWN"))

    def test_missing_camera_moving_is_false(self) -> None:
        self.assertFalse(ledger_input_from_state(state(vision_runtime={})).camera_moving)

    def test_on_break_from_session_state(self) -> None:
        self.assertTrue(ledger_input_from_state(state(session={"state": "BREAK"})).on_break)
        self.assertFalse(ledger_input_from_state(state(session=None)).on_break)

    def test_chair_occupied_needs_a_connected_chair_and_a_fact(self) -> None:
        fact = {"type": "SEAT", "occupied": True, "boot_id": "b", "seq": 1}
        live = state(chair={"status": "connected", "last_fact": fact})
        self.assertIs(ledger_input_from_state(live).chair_occupied, True)
        vacant = state(chair={"status": "connected", "last_fact": {**fact, "occupied": False}})
        self.assertIs(ledger_input_from_state(vacant).chair_occupied, False)
        for chair in (
            {"status": "bridge_offline", "last_fact": fact},
            {"status": "connected", "last_fact": None},
            {"status": "unreachable", "last_fact": fact},
        ):
            self.assertIsNone(ledger_input_from_state(state(chair=chair)).chair_occupied)

    def test_chair_occupied_is_none_when_the_engine_dropped_the_chair_reading(self) -> None:
        fact = {"type": "SEAT", "occupied": True, "boot_id": "b", "seq": 1}
        stale = state(
            chair={"status": "connected", "last_fact": fact},
            sensors={"occupied": None, "person_detected": True, "posture": "GOOD", "vision_available": True},
        )
        self.assertIsNone(ledger_input_from_state(stale).chair_occupied)


if __name__ == "__main__":
    unittest.main()
