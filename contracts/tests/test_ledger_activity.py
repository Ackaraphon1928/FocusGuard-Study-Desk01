import unittest
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import ValidationError

from parentsense_contracts.activity import (
    ACTIVITY_CATEGORY,
    ActivityLabel,
    CheckTrigger,
    Verdict,
)
from parentsense_contracts.assignment import AssignmentState, HandinMethod
from parentsense_contracts.evidence import EvidenceKind, EvidencePhoto
from parentsense_contracts.handin import Completion, HandinVerdict
from parentsense_contracts.ledger import (
    ConditionsSummary,
    LedgerCategory,
    LedgerRun,
    LedgerTotals,
    UnverifiedReason,
    WindowSummary,
)

BKK = timezone(timedelta(hours=7))
T0 = datetime(2026, 12, 1, 17, 0, tzinfo=BKK)
C = LedgerCategory
R = UnverifiedReason
L = ActivityLabel

HANDIN_JSON = """
{ "handin_id": "hi-88", "method": "photo", "matches_subject": "YES",
  "material": "printed math worksheet", "completion": "MOSTLY", "confidence": 0.82,
  "evidence": "Most of the 12 questions have handwritten working; questions 11–12 appear blank.",
  "reuse_suspected": false, "late": false }
"""


def seconds(**overrides: int) -> dict[LedgerCategory, int]:
    base = {c: 0 for c in LedgerCategory}
    for key, value in overrides.items():
        base[LedgerCategory(key.rstrip("_"))] = value
    return base


def make_run(**overrides: Any) -> LedgerRun:
    fields: dict[str, Any] = {
        "category": C.on_task,
        "reason": None,
        "start": T0,
        "seconds": 30,
    }
    fields.update(overrides)
    return LedgerRun(**fields)


def make_totals(**overrides: Any) -> LedgerTotals:
    fields: dict[str, Any] = {"seconds": seconds(), "unverified_by_reason": {}}
    fields.update(overrides)
    return LedgerTotals(**fields)


def make_conditions(**overrides: Any) -> ConditionsSummary:
    fields: dict[str, Any] = {
        "temperature_c_avg": 28.5,
        "humidity_percent_avg": 60.0,
        "noise_dbfs_avg": -35.0,
        "posture_good_ratio": 0.7,
        "motion_episodes": 3,
        "posture_warnings": 2,
    }
    fields.update(overrides)
    return ConditionsSummary(**fields)


def make_summary(**overrides: Any) -> WindowSummary:
    fields: dict[str, Any] = {
        "assignment_id": "a-1",
        "attempt": 1,
        "started_at": T0,
        "ended_at": T0 + timedelta(minutes=45),
        "end_state": AssignmentState.FINISHED,
        "totals": make_totals(),
        "phone_parked_seconds": 0,
        "conditions": make_conditions(),
        "handin_id": None,
        "clock_unsynced": False,
        "lock_violations": 0,
    }
    fields.update(overrides)
    return WindowSummary(**fields)


def make_verdict(**overrides: Any) -> Verdict:
    fields: dict[str, Any] = {
        "check_id": "c-1",
        "label": L.WRITING,
        "confidence": 0.9,
        "tier": 2,
        "trigger": CheckTrigger.T1,
        "captured_at": T0,
    }
    fields.update(overrides)
    return Verdict(**fields)


def make_handin(**overrides: Any) -> HandinVerdict:
    fields: dict[str, Any] = {
        "handin_id": "hi-1",
        "method": HandinMethod.photo,
        "matches_subject": "YES",
        "material": "worksheet",
        "completion": Completion.COMPLETE,
        "confidence": 0.9,
        "evidence": "All questions answered.",
        "reuse_suspected": False,
        "late": False,
    }
    fields.update(overrides)
    return HandinVerdict(**fields)


def make_photo(**overrides: Any) -> EvidencePhoto:
    fields: dict[str, Any] = {
        "evidence_id": "ev-1",
        "assignment_id": "a-1",
        "attempt": 1,
        "kind": EvidenceKind.off_task,
        "label": "PHONE_IN_USE",
        "at": T0,
    }
    fields.update(overrides)
    return EvidencePhoto(**fields)


class EnumTests(unittest.TestCase):
    def test_enum_values(self) -> None:
        self.assertEqual(C.break_.value, "break")
        self.assertEqual(
            {c.value for c in C},
            {"on_task", "screen", "off_task", "break", "unverified", "paused", "offline"},
        )
        self.assertEqual(len(UnverifiedReason), 11)
        self.assertEqual(R.budget_exhausted.value, "budget_exhausted")
        self.assertEqual(len(ActivityLabel), 7)
        self.assertEqual([t.value for t in CheckTrigger], ["T1", "T2", "T3", "T4", "T5", "T6"])
        self.assertEqual(Completion.SELF_REPORTED.value, "SELF_REPORTED")
        self.assertEqual({k.value for k in EvidenceKind}, {"off_task", "posture"})


class ActivityTests(unittest.TestCase):
    def test_activity_categories_match_spec(self) -> None:
        self.assertIs(ACTIVITY_CATEGORY[L.WRITING], C.on_task)
        self.assertIs(ACTIVITY_CATEGORY[L.READING], C.on_task)
        self.assertIs(ACTIVITY_CATEGORY[L.SCREEN_WORK], C.screen)
        self.assertIs(ACTIVITY_CATEGORY[L.PHONE_IN_USE], C.off_task)
        self.assertIs(ACTIVITY_CATEGORY[L.HEAD_DOWN], C.off_task)
        self.assertIs(ACTIVITY_CATEGORY[L.OTHER], C.off_task)
        self.assertIs(ACTIVITY_CATEGORY[L.UNCLEAR], C.unverified)
        for label in ActivityLabel:
            self.assertIn(label, ACTIVITY_CATEGORY)

    def test_activity_category_is_immutable(self) -> None:
        with self.assertRaises(TypeError):
            ACTIVITY_CATEGORY[L.OTHER] = C.on_task  # type: ignore[index]

    def test_unclear_verdict_needs_reason(self) -> None:
        with self.assertRaises(ValidationError):
            make_verdict(label=L.UNCLEAR, reason=None)
        with self.assertRaises(ValidationError):
            make_verdict(label=L.WRITING, reason=R.no_check)

    def test_valid_verdicts(self) -> None:
        v = make_verdict(label=L.UNCLEAR, reason=R.unclear)
        self.assertIs(v.reason, R.unclear)
        ok = make_verdict()
        self.assertIsNone(ok.reason)
        self.assertFalse(ok.phone_parked)
        self.assertIsNone(ok.cmd_id)
        self.assertIsNone(ok.material)
        self.assertIsNone(ok.evidence)

    def test_verdict_bounds(self) -> None:
        for bad in (-0.01, 1.01):
            with self.assertRaises(ValidationError):
                make_verdict(confidence=bad)
        make_verdict(confidence=0.0)
        make_verdict(confidence=1.0)
        with self.assertRaises(ValidationError):
            make_verdict(tier=4)
        with self.assertRaises(ValidationError):
            make_verdict(evidence="x" * 201)
        make_verdict(evidence="x" * 200)
        with self.assertRaises(ValidationError):
            make_verdict(captured_at=datetime(2026, 12, 1, 17, 0))

    def test_verdict_json_round_trip(self) -> None:
        v = make_verdict(label=L.UNCLEAR, reason=R.ai_unavailable, cmd_id="cmd-1")
        self.assertEqual(Verdict.model_validate_json(v.model_dump_json()), v)


class LedgerRunTests(unittest.TestCase):
    def test_run_reason_only_for_unverified(self) -> None:
        with self.assertRaises(ValidationError):
            make_run(category=C.on_task, reason=R.unclear)
        with self.assertRaises(ValidationError):
            make_run(category=C.unverified, reason=None)

    def test_valid_runs(self) -> None:
        self.assertIs(make_run(category=C.unverified, reason=R.no_check).reason, R.no_check)
        self.assertIsNone(make_run(category=C.break_).reason)

    def test_run_seconds_at_least_one(self) -> None:
        with self.assertRaises(ValidationError):
            make_run(seconds=0)
        make_run(seconds=1)


class LedgerTotalsTests(unittest.TestCase):
    def test_totals_require_all_categories(self) -> None:
        partial = seconds()
        del partial[C.offline]
        with self.assertRaises(ValidationError):
            make_totals(seconds=partial)
        totals = make_totals(
            seconds={
                C.on_task: 60,
                C.screen: 10,
                C.off_task: 5,
                C.unverified: 20,
                C.break_: 30,
                C.paused: 0,
                C.offline: 0,
            }
        )
        self.assertEqual(totals.present_seconds, 95)

    def test_totals_values_non_negative(self) -> None:
        with self.assertRaises(ValidationError):
            make_totals(seconds=seconds(on_task=-1))
        with self.assertRaises(ValidationError):
            make_totals(unverified_by_reason={R.no_check: -1})

    def test_unverified_by_reason_accepts_any_subset(self) -> None:
        self.assertEqual(make_totals().unverified_by_reason, {})
        t = make_totals(unverified_by_reason={R.camera_dark: 4, R.no_check: 9})
        self.assertEqual(t.unverified_by_reason[R.camera_dark], 4)

    def test_json_with_string_keys_parses(self) -> None:
        raw = (
            '{"seconds": {"on_task": 60, "screen": 10, "off_task": 5, "break": 30,'
            ' "unverified": 20, "paused": 0, "offline": 0},'
            ' "unverified_by_reason": {"no_check": 12, "camera_dark": 8}}'
        )
        t = LedgerTotals.model_validate_json(raw)
        self.assertEqual(t.seconds[C.break_], 30)
        self.assertEqual(t.unverified_by_reason[R.camera_dark], 8)
        self.assertEqual(t.present_seconds, 95)
        self.assertEqual(LedgerTotals.model_validate_json(t.model_dump_json()), t)

    def test_json_missing_category_raises(self) -> None:
        with self.assertRaises(ValidationError):
            LedgerTotals.model_validate_json(
                '{"seconds": {"on_task": 1}, "unverified_by_reason": {}}'
            )


class ConditionsAndSummaryTests(unittest.TestCase):
    def test_conditions_allow_missing_data(self) -> None:
        c = make_conditions(
            temperature_c_avg=None,
            humidity_percent_avg=None,
            noise_dbfs_avg=None,
            posture_good_ratio=None,
            motion_episodes=None,
        )
        self.assertIsNone(c.posture_good_ratio)

    def test_conditions_bounds(self) -> None:
        for bad in (-0.1, 1.1):
            with self.assertRaises(ValidationError):
                make_conditions(posture_good_ratio=bad)
        with self.assertRaises(ValidationError):
            make_conditions(motion_episodes=-1)
        with self.assertRaises(ValidationError):
            make_conditions(posture_warnings=-1)

    def test_summary_valid(self) -> None:
        s = make_summary(handin_id="hi-1")
        self.assertIs(s.end_state, AssignmentState.FINISHED)
        self.assertEqual(s.lock_violations, 0)

    def test_summary_bounds(self) -> None:
        with self.assertRaises(ValidationError):
            make_summary(attempt=0)
        with self.assertRaises(ValidationError):
            make_summary(phone_parked_seconds=-1)
        with self.assertRaises(ValidationError):
            make_summary(lock_violations=-1)

    def test_summary_ended_not_before_started(self) -> None:
        with self.assertRaises(ValidationError):
            make_summary(ended_at=T0 - timedelta(seconds=1))
        make_summary(ended_at=T0)

    def test_summary_naive_datetime_raises(self) -> None:
        with self.assertRaises(ValidationError):
            make_summary(started_at=datetime(2026, 12, 1, 17, 0))

    def test_summary_json_round_trip(self) -> None:
        s = make_summary(totals=make_totals(unverified_by_reason={R.no_check: 3}))
        self.assertEqual(WindowSummary.model_validate_json(s.model_dump_json()), s)


class HandinVerdictTests(unittest.TestCase):
    def test_handin_example_parses(self) -> None:
        v = HandinVerdict.model_validate_json(HANDIN_JSON)
        self.assertIs(v.method, HandinMethod.photo)
        self.assertIs(v.completion, Completion.MOSTLY)
        self.assertEqual(v.matches_subject, "YES")
        self.assertEqual(v.confidence, 0.82)
        self.assertFalse(v.reuse_suspected)

    def test_mark_done_requires_self_reported(self) -> None:
        with self.assertRaises(ValidationError):
            make_handin(method=HandinMethod.mark_done, matches_subject=None)

    def test_self_reported_requires_mark_done(self) -> None:
        with self.assertRaises(ValidationError):
            make_handin(method=HandinMethod.photo, completion=Completion.SELF_REPORTED)

    def test_mark_done_has_no_subject_match(self) -> None:
        with self.assertRaises(ValidationError):
            make_handin(
                method=HandinMethod.mark_done,
                completion=Completion.SELF_REPORTED,
                matches_subject="YES",
            )

    def test_valid_mark_done(self) -> None:
        v = make_handin(
            method=HandinMethod.mark_done,
            completion=Completion.SELF_REPORTED,
            matches_subject=None,
            material=None,
            confidence=None,
            evidence=None,
        )
        self.assertIsNone(v.confidence)

    def test_matches_subject_values(self) -> None:
        for ok in ("YES", "NO", "UNCLEAR"):
            make_handin(matches_subject=ok)
        with self.assertRaises(ValidationError):
            make_handin(matches_subject="MAYBE")

    def test_confidence_bounds(self) -> None:
        for bad in (-0.01, 1.01):
            with self.assertRaises(ValidationError):
                make_handin(confidence=bad)


class EvidencePhotoTests(unittest.TestCase):
    def test_defaults(self) -> None:
        p = make_photo()
        self.assertFalse(p.disputed)
        self.assertIsNone(p.dispute_note)

    def test_attempt_and_label(self) -> None:
        with self.assertRaises(ValidationError):
            make_photo(attempt=0)
        with self.assertRaises(ValidationError):
            make_photo(label="")

    def test_dispute_note_needs_dispute(self) -> None:
        with self.assertRaises(ValidationError):
            make_photo(disputed=False, dispute_note="that was a pencil")
        p = make_photo(disputed=True, dispute_note="that was a pencil")
        self.assertEqual(p.dispute_note, "that was a pencil")
        self.assertTrue(make_photo(disputed=True).disputed)

    def test_dispute_note_length(self) -> None:
        make_photo(disputed=True, dispute_note="x" * 140)
        with self.assertRaises(ValidationError):
            make_photo(disputed=True, dispute_note="x" * 141)

    def test_naive_datetime_raises(self) -> None:
        with self.assertRaises(ValidationError):
            make_photo(at=datetime(2026, 12, 1, 17, 0))

    def test_json_round_trip(self) -> None:
        p = make_photo(kind=EvidenceKind.posture, disputed=True, dispute_note="n")
        self.assertEqual(EvidencePhoto.model_validate_json(p.model_dump_json()), p)


if __name__ == "__main__":
    unittest.main()
