import unittest
from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import ValidationError

from parentsense_contracts.assignment import (
    LATE_WINDOW,
    TERMINAL_STATES,
    TRANSITIONS,
    Assignment,
    AssignmentKind,
    AssignmentState,
    HandinMethod,
    WorkType,
    can_transition,
)

S = AssignmentState
BKK = timezone(timedelta(hours=7))

SPEC_EDGES: list[tuple[AssignmentState, AssignmentState]] = [
    (S.SCHEDULED, S.ACTIVE),
    (S.ACTIVE, S.PAUSED),
    (S.PAUSED, S.ACTIVE),
    (S.ACTIVE, S.HANDIN_PENDING),
    (S.PAUSED, S.HANDIN_PENDING),
    (S.HANDIN_PENDING, S.ACTIVE),
    (S.HANDIN_PENDING, S.SUBMITTED),
    (S.SUBMITTED, S.ACCEPTED),
    (S.SUBMITTED, S.SCHEDULED),
    (S.ACTIVE, S.FINISHED),
    (S.PAUSED, S.FINISHED),
    (S.SCHEDULED, S.OVERDUE),
    (S.ACTIVE, S.OVERDUE),
    (S.PAUSED, S.OVERDUE),
    (S.OVERDUE, S.HANDIN_PENDING),
    (S.SCHEDULED, S.CANCELLED),
    (S.ACTIVE, S.CANCELLED),
    (S.PAUSED, S.CANCELLED),
    (S.OVERDUE, S.CANCELLED),
]

SPEC_JSON = """
{
  "assignment_id": "a-0142",
  "household_id": "h-17", "thing_id": "desk001", "student_id": "s-5",
  "created_by": "guardian:u-3",
  "kind": "homework",
  "title": "Math worksheet 4.2", "subject": "math",
  "work_type": "paper",
  "start_after": "2026-12-01T17:00:00+07:00",
  "due_by": "2026-12-01T20:00:00+07:00",
  "expected_minutes": 45,
  "handin_methods": ["photo", "mark_done"],
  "handin_default": "photo",
  "allow_late": true,
  "repeat": null,
  "state": "SCHEDULED", "redo_count": 0, "seen_at": null
}
"""


def make(**overrides: Any) -> Assignment:
    fields: dict[str, Any] = {
        "assignment_id": "a-1",
        "household_id": "h-1",
        "thing_id": "desk001",
        "student_id": "s-1",
        "created_by": "guardian:u-1",
        "kind": AssignmentKind.homework,
        "title": "Reading",
        "subject": "english",
        "work_type": WorkType.paper,
        "start_after": datetime(2026, 12, 1, 17, 0, tzinfo=BKK),
        "due_by": datetime(2026, 12, 1, 20, 0, tzinfo=BKK),
        "expected_minutes": 30,
        "handin_methods": (HandinMethod.photo, HandinMethod.mark_done),
        "handin_default": HandinMethod.photo,
        "allow_late": False,
    }
    fields.update(overrides)
    return Assignment(**fields)


class TransitionTests(unittest.TestCase):
    def test_every_spec_edge_is_allowed(self) -> None:
        self.assertEqual(len(SPEC_EDGES), 19)
        self.assertEqual(len(set(SPEC_EDGES)), 19)
        for a, b in SPEC_EDGES:
            with self.subTest(edge=(a, b)):
                self.assertTrue(can_transition(a, b))

    def test_no_edges_beyond_the_spec(self) -> None:
        total = sum(len(v) for v in TRANSITIONS.values())
        self.assertEqual(total, 19)
        for a in AssignmentState:
            for b in AssignmentState:
                self.assertEqual(can_transition(a, b), (a, b) in SPEC_EDGES)

    def test_every_state_has_a_key(self) -> None:
        self.assertEqual(set(TRANSITIONS), set(AssignmentState))

    def test_terminal_states_have_no_exits(self) -> None:
        self.assertEqual(TERMINAL_STATES, {S.ACCEPTED, S.FINISHED, S.CANCELLED})
        for s in TERMINAL_STATES:
            self.assertEqual(TRANSITIONS[s], frozenset())

    def test_finished_cannot_restart(self) -> None:
        self.assertFalse(can_transition(S.FINISHED, S.ACTIVE))

    def test_transitions_are_immutable(self) -> None:
        with self.assertRaises(TypeError):
            TRANSITIONS[S.ACTIVE] = frozenset()  # type: ignore[index]

    def test_late_window(self) -> None:
        self.assertEqual(LATE_WINDOW, timedelta(hours=24))

    def test_enum_values(self) -> None:
        self.assertEqual(S.HANDIN_PENDING.value, "HANDIN_PENDING")
        self.assertEqual(AssignmentKind.study_block.value, "study_block")
        self.assertEqual(WorkType.mixed.value, "mixed")
        self.assertEqual(HandinMethod.mark_done.value, "mark_done")


class AssignmentTests(unittest.TestCase):
    def test_spec_example_parses(self) -> None:
        a = Assignment.model_validate_json(SPEC_JSON)
        self.assertEqual(a.attempt, 1)
        self.assertEqual(a.state, S.SCHEDULED)
        self.assertIsNone(a.repeat)
        self.assertEqual(a.handin_methods, (HandinMethod.photo, HandinMethod.mark_done))

    def test_attempt_follows_redo_count(self) -> None:
        self.assertEqual(make(redo_count=2).attempt, 3)

    def test_description_defaults_to_none(self) -> None:
        self.assertIsNone(make().description)
        self.assertIsNone(Assignment.model_validate_json(SPEC_JSON).description)

    def test_description_is_stripped(self) -> None:
        self.assertEqual(make(description="  Exercises 1-12.  \n").description, "Exercises 1-12.")

    def test_blank_description_becomes_none(self) -> None:
        for blank in ("", "   ", "\n\t"):
            with self.subTest(blank=blank):
                self.assertIsNone(make(description=blank).description)

    def test_description_length_limit(self) -> None:
        self.assertEqual(len(make(description="x" * 500).description or ""), 500)
        with self.assertRaises(ValidationError):
            make(description="x" * 501)

    def test_description_is_checked_after_stripping(self) -> None:
        self.assertEqual(len(make(description=" " + "x" * 500 + " ").description or ""), 500)

    def test_description_must_be_a_string(self) -> None:
        with self.assertRaises(ValidationError):
            make(description=5)

    def test_frozen(self) -> None:
        a = make()
        with self.assertRaises(ValidationError):
            a.title = "x"  # type: ignore[misc]

    def test_extra_forbidden(self) -> None:
        with self.assertRaises(ValidationError):
            make(bogus=1)

    def test_study_block_has_no_handin(self) -> None:
        with self.assertRaises(ValidationError):
            make(
                kind=AssignmentKind.study_block,
                handin_methods=(HandinMethod.photo,),
                handin_default=None,
            )
        with self.assertRaises(ValidationError):
            make(
                kind=AssignmentKind.study_block,
                handin_methods=(),
                handin_default=HandinMethod.photo,
            )

    def test_study_block_valid(self) -> None:
        a = make(kind=AssignmentKind.study_block, handin_methods=(), handin_default=None)
        self.assertEqual(a.handin_methods, ())

    def test_homework_default_must_be_allowed(self) -> None:
        with self.assertRaises(ValidationError):
            make(
                handin_methods=(HandinMethod.mark_done,),
                handin_default=HandinMethod.photo,
            )

    def test_homework_needs_methods_without_duplicates(self) -> None:
        with self.assertRaises(ValidationError):
            make(handin_methods=(), handin_default=None)
        with self.assertRaises(ValidationError):
            make(
                handin_methods=(HandinMethod.photo, HandinMethod.photo),
                handin_default=None,
            )

    def test_homework_default_may_be_none(self) -> None:
        self.assertIsNone(make(handin_default=None).handin_default)

    def test_due_after_start(self) -> None:
        start = datetime(2026, 12, 1, 17, 0, tzinfo=BKK)
        with self.assertRaises(ValidationError):
            make(start_after=start, due_by=start)
        with self.assertRaises(ValidationError):
            make(start_after=start, due_by=start - timedelta(minutes=1))

    def test_naive_datetimes_raise(self) -> None:
        with self.assertRaises(ValidationError):
            make(start_after=datetime(2026, 12, 1, 17, 0))
        with self.assertRaises(ValidationError):
            make(due_by=datetime(2026, 12, 1, 20, 0))
        with self.assertRaises(ValidationError):
            make(seen_at=datetime(2026, 12, 1, 18, 0))

    def test_field_bounds(self) -> None:
        for field, bad in [
            ("title", ""),
            ("title", "x" * 81),
            ("subject", ""),
            ("subject", "x" * 41),
            ("expected_minutes", 4),
            ("expected_minutes", 241),
            ("redo_count", -1),
        ]:
            with self.subTest(field=field, bad=bad):
                with self.assertRaises(ValidationError):
                    make(**{field: bad})
        make(title="x" * 80, subject="x" * 40, expected_minutes=5)
        make(expected_minutes=240)

    def test_repeat_must_be_none(self) -> None:
        with self.assertRaises(ValidationError):
            make(repeat={"days": ["MON"]})

    def test_strict_rejects_str_enum_in_python_mode(self) -> None:
        with self.assertRaises(ValidationError):
            make(kind="homework")


if __name__ == "__main__":
    unittest.main()
