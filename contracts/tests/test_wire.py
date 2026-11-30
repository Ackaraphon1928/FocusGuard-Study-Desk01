import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError

from parentsense_contracts.activity import ActivityLabel, CheckTrigger, Verdict
from parentsense_contracts.assignment import (
    AssignmentKind,
    AssignmentState,
    HandinMethod,
    WorkType,
)
from parentsense_contracts.cmd import AckStatus, Command, CommandAck, CommandKind
from parentsense_contracts.family import AgeProfile, FamilyRules, SpotChecks
from parentsense_contracts.handin import Completion, HandinVerdict
from parentsense_contracts.mqtt import (
    ActivityMessage,
    AssignmentMessage,
    ChairMessage,
    EnvironmentMessage,
    Envelope,
    HandinResultMessage,
    HealthMessage,
    PostureMessage,
    device_topic,
    live_topic,
)
from parentsense_contracts.shadow import (
    AssignmentItem,
    AssignmentsDesired,
    AssignmentsReported,
    Decision,
    PairingReport,
    ReportedFamilyRules,
    ReportedPairing,
    SettingsDesired,
    SettingsReported,
    assignments_shadow_fits,
)

FIXTURES = Path(__file__).parent / "fixtures"
UTC = timezone.utc
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def load(name: str) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return doc


def envelope_fields(**overrides: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "event_id": str(uuid.uuid4()),
        "thing_id": "desk001",
        "ts": T0,
        "source": "hardware",
        "clock_synced": True,
    }
    fields.update(overrides)
    return fields


def strip_nones(value: Any) -> Any:
    """Recursively drop ``None`` values, as AWS IoT Shadows drop nulls."""
    if isinstance(value, dict):
        d = cast("dict[str, Any]", value)
        return {k: strip_nones(v) for k, v in d.items() if v is not None}
    if isinstance(value, list):
        return [strip_nones(v) for v in cast("list[Any]", value)]
    return value


def merged(fields: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return {**fields, **overrides}


def make_item(n: int = 0, **overrides: Any) -> AssignmentItem:
    fields: dict[str, Any] = {
        "id": f"a-{n:04d}",
        "kind": AssignmentKind.homework,
        "title": "t" * 80,
        "subject": "math",
        "work_type": WorkType.paper,
        "start_after": T0,
        "due_by": T0 + timedelta(hours=2),
        "expected_minutes": 45,
        "handin_methods": (HandinMethod.photo, HandinMethod.mark_done),
        "handin_default": HandinMethod.photo,
        "allow_late": True,
    }
    fields.update(overrides)
    return AssignmentItem(**fields)


def make_doc(items: tuple[AssignmentItem, ...], **overrides: Any) -> AssignmentsDesired:
    fields: dict[str, Any] = {
        "version": 1,
        "items": items,
        "decisions": {},
        "cancelled": (),
    }
    fields.update(overrides)
    return AssignmentsDesired(**fields)


def make_command(**overrides: Any) -> Command:
    fields: dict[str, Any] = {
        "cmd_id": "cmd-1",
        "kind": CommandKind.capture_now,
        "issued_at": T0,
        "expires_at": T0 + timedelta(seconds=30),
        "message": None,
    }
    fields.update(overrides)
    return Command(**fields)


class TopicTests(unittest.TestCase):
    def test_topics(self) -> None:
        self.assertEqual(
            device_topic("desk001", "cmd/ack"), "parentsense/v1/desk001/cmd/ack"
        )
        self.assertEqual(
            live_topic("h-17", "desk001", "posture"),
            "parentsense/v1/live/h-17/desk001/posture",
        )


class EnvelopeTests(unittest.TestCase):
    def test_envelope_event_id_is_uuid(self) -> None:
        Envelope(**envelope_fields())
        for bad in ("not-a-uuid", "", str(uuid.uuid1()), "x" * 36):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                Envelope(**envelope_fields(event_id=bad))

    def test_event_id_must_be_canonical(self) -> None:
        canonical = str(uuid.uuid4())
        bad = (
            canonical.upper(),
            canonical.replace("-", ""),
            "{" + canonical + "}",
            "urn:uuid:" + canonical,
        )
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                Envelope(**envelope_fields(event_id=value))

    def test_defaults_and_schema_version(self) -> None:
        e = Envelope(**envelope_fields())
        self.assertEqual(e.schema_version, 1)
        self.assertIsNone(e.assignment_id)
        self.assertIsNone(e.attempt)
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(schema_version=2))

    def test_assignment_id_and_attempt_go_together(self) -> None:
        Envelope(**envelope_fields(assignment_id="a-1", attempt=2))
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(assignment_id="a-1"))
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(attempt=1))
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(assignment_id="a-1", attempt=0))

    def test_naive_ts_rejected_and_bad_source(self) -> None:
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(ts=datetime(2026, 12, 1, 10, 0)))
        with self.assertRaises(ValidationError):
            Envelope(**envelope_fields(source="cloud"))

    def test_chair_message_requires_explicit_none(self) -> None:
        fields = envelope_fields(
            occupied=None,
            episode_duration_ms=None,
            gyro_rms_deg_s=None,
            accel_dyn_g=None,
            imu_ok=None,
        )
        ChairMessage(**fields)
        del fields["occupied"]
        with self.assertRaises(ValidationError):
            ChairMessage(**fields)
        with self.assertRaises(ValidationError):
            ChairMessage(**merged(fields, occupied=2))

    def test_environment_message_nullable(self) -> None:
        m = EnvironmentMessage(
            **envelope_fields(temperature_c=None, humidity_percent=None, noise_dbfs=-30.5)
        )
        self.assertIsNone(m.temperature_c)
        with self.assertRaises(ValidationError):
            EnvironmentMessage(**envelope_fields(noise_dbfs=-30.5))

    def test_posture_message_label(self) -> None:
        fields = envelope_fields(
            label="SLOUCH", confidence=0.8, model="mp", tracker_state=None, fps=None
        )
        PostureMessage(**fields)
        with self.assertRaises(ValidationError):
            PostureMessage(**merged(fields, label="BAD"))

    def test_assignment_message_needs_assignment_id(self) -> None:
        fields = envelope_fields(
            assignment_id="a-1",
            attempt=1,
            state=AssignmentState.ACTIVE,
            at=T0,
            totals=None,
            summary=None,
            handin_id=None,
        )
        AssignmentMessage(**fields)
        for key in ("assignment_id", "attempt"):
            with self.subTest(key=key), self.assertRaises(ValidationError):
                AssignmentMessage(**merged(fields, **{key: None}))

    def test_handin_result_message(self) -> None:
        verdict = HandinVerdict(
            handin_id="hi-1",
            method=HandinMethod.photo,
            matches_subject="YES",
            material="worksheet",
            completion=Completion.COMPLETE,
            confidence=0.9,
            evidence=None,
            reuse_suspected=False,
            late=False,
        )
        fields = envelope_fields(assignment_id="a-1", attempt=1, verdict=verdict)
        HandinResultMessage(**fields)
        with self.assertRaises(ValidationError):
            HandinResultMessage(**merged(fields, assignment_id=None, attempt=None))

    def test_activity_message(self) -> None:
        verdict = Verdict(
            check_id="c-1",
            label=ActivityLabel.WRITING,
            confidence=0.9,
            tier=2,
            trigger=CheckTrigger.T1,
            captured_at=T0,
        )
        m = ActivityMessage(**envelope_fields(verdict=verdict))
        self.assertEqual(m.verdict.check_id, "c-1")

    def test_health_message(self) -> None:
        fields = envelope_fields(
            online=True,
            versions={"edge": "1.0"},
            pi_temperature_c=None,
            outbox_depth=0,
            locked=False,
            chair_link="ok",
        )
        HealthMessage(**fields)
        with self.assertRaises(ValidationError):
            HealthMessage(**merged(fields, outbox_depth=-1))


class ShadowTests(unittest.TestCase):
    def test_spec_shadows_parse(self) -> None:
        settings = load("settings_shadow.json")
        desired = SettingsDesired.model_validate_json(json.dumps(settings["desired"]))
        reported = SettingsReported.model_validate_json(json.dumps(settings["reported"]))
        self.assertEqual(desired.config_version, 6)
        self.assertIsNone(desired.household_id)
        assert desired.family is not None and reported.family is not None
        self.assertIs(desired.family.spot_checks, SpotChecks.frequent)
        self.assertIs(reported.family.spot_checks, SpotChecks.frequent)
        self.assertEqual(reported.self_sharing["session_reports"], True)
        self.assertFalse(reported.sharing_paused)
        self.assertIsNone(reported.pairing)
        self.assertFalse(reported.paired)
        assert reported.comfort_proposal is not None
        self.assertEqual(reported.comfort_proposal["status"], "DECLINED")

        assignments = load("assignments_shadow.json")
        a_desired = AssignmentsDesired.model_validate_json(json.dumps(assignments["desired"]))
        a_reported = AssignmentsReported.model_validate_json(json.dumps(assignments["reported"]))
        self.assertEqual(a_desired.items[0].id, "a-0142")
        self.assertEqual(a_desired.decisions["a-0139"].action, "REDO")
        self.assertEqual(a_desired.decisions["a-0139"].note, "Show the working for Q5")
        self.assertEqual(a_desired.cancelled, ("a-0140",))
        self.assertIs(a_reported.states["a-0140"], AssignmentState.CANCELLED)
        self.assertEqual(a_reported.seen["a-0142"], datetime(2026, 12, 1, 16, 20, tzinfo=UTC))
        self.assertTrue(assignments_shadow_fits(a_desired))

    def test_reported_ignores_unknown_fields(self) -> None:
        reported = load("settings_shadow.json")["reported"]
        reported["future_field"] = 1
        SettingsReported.model_validate_json(json.dumps(reported))
        nested = load("settings_shadow.json")["reported"]
        nested["family"]["future_rule"] = 1
        nested["family"]["evidence_photos"]["future_kind"] = True
        nested["pairing"] = {
            "code_hash": "abc",
            "expires_at": "2026-12-01T10:00:00Z",
            "future_field": 1,
        }
        parsed = SettingsReported.model_validate_json(json.dumps(nested))
        assert parsed.pairing is not None
        self.assertEqual(parsed.pairing.code_hash, "abc")
        desired_family = load("settings_shadow.json")["desired"]
        desired_family["family"]["future_rule"] = 1
        with self.assertRaises(ValidationError):
            SettingsDesired.model_validate_json(json.dumps(desired_family))
        desired = load("settings_shadow.json")["desired"]
        desired["future_field"] = 1
        with self.assertRaises(ValidationError):
            SettingsDesired.model_validate_json(json.dumps(desired))
        a_reported = load("assignments_shadow.json")["reported"]
        a_reported["future_field"] = 1
        AssignmentsReported.model_validate_json(json.dumps(a_reported))
        a_desired = load("assignments_shadow.json")["desired"]
        a_desired["future_field"] = 1
        with self.assertRaises(ValidationError):
            AssignmentsDesired.model_validate_json(json.dumps(a_desired))

    def test_null_stripped_documents_parse(self) -> None:
        settings = strip_nones(load("settings_shadow.json")["desired"])
        SettingsDesired.model_validate_json(json.dumps(settings))
        doc = load("assignments_shadow.json")["desired"]
        doc["items"].append(
            {
                "id": "a-0143",
                "kind": "study_block",
                "title": "Revise",
                "subject": "math",
                "work_type": "paper",
                "start_after": "2026-12-01T13:00:00Z",
                "due_by": "2026-12-01T14:00:00Z",
                "expected_minutes": 45,
                "handin_methods": [],
                "handin_default": None,
                "allow_late": False,
            }
        )
        doc["decisions"]["a-0141"] = {"action": "ACCEPT", "due_by": None, "note": None}
        stripped = strip_nones(doc)
        self.assertNotIn("handin_default", stripped["items"][1])
        self.assertNotIn("due_by", stripped["decisions"]["a-0141"])
        parsed = AssignmentsDesired.model_validate_json(json.dumps(stripped))
        self.assertIsNone(parsed.items[1].handin_default)
        self.assertEqual(parsed.decisions["a-0141"], Decision(action="ACCEPT"))

    def test_empty_containers_may_be_dropped(self) -> None:
        doc = AssignmentsDesired.model_validate_json('{"version": 1, "items": []}')
        self.assertEqual(doc.decisions, {})
        self.assertEqual(doc.cancelled, ())

    def test_decision_parses_with_only_action(self) -> None:
        d = Decision.model_validate_json('{"action":"ACCEPT"}')
        self.assertIsNone(d.due_by)
        self.assertIsNone(d.note)
        with self.assertRaises(ValidationError):
            Decision.model_validate_json('{"action":"REDO"}')

    def test_versions_are_not_negative(self) -> None:
        with self.assertRaises(ValidationError):
            SettingsDesired(config_version=-1)
        with self.assertRaises(ValidationError):
            SettingsReported(config_version=-1)
        with self.assertRaises(ValidationError):
            make_doc((), version=-1)
        with self.assertRaises(ValidationError):
            AssignmentsReported(version=-1, states={}, seen={})
        SettingsDesired(config_version=0)
        make_doc((), version=0)

    def test_reported_accepts_base_family_and_pairing(self) -> None:
        rules = FamilyRules(enforcement_buzzer=True, age_profile=AgeProfile.solo)
        report = PairingReport(code_hash="abc", expires_at=T0)
        r = SettingsReported(config_version=1, family=rules, pairing=report)  # pyright: ignore[reportArgumentType]
        assert r.family is not None and r.pairing is not None
        self.assertIsInstance(r.family, ReportedFamilyRules)
        self.assertIsInstance(r.pairing, ReportedPairing)
        self.assertEqual(r.family.model_dump(), rules.model_dump())
        self.assertEqual(r.pairing.model_dump(), report.model_dump())
        again = SettingsReported(config_version=1, family=r.family, pairing=r.pairing)
        self.assertEqual(again, r)

    def test_from_rules_and_from_report_round_trip(self) -> None:
        rules = FamilyRules(enforcement_buzzer=False, age_profile=AgeProfile.elementary)
        reported = ReportedFamilyRules.from_rules(rules)
        self.assertEqual(reported.model_dump(), rules.model_dump())
        self.assertEqual(ReportedFamilyRules.from_rules(rules), reported)
        report = PairingReport(code_hash="abc", expires_at=T0)
        rp = ReportedPairing.from_report(report)
        self.assertEqual(rp.model_dump(), report.model_dump())
        r = SettingsReported(config_version=1, family=reported, pairing=rp)
        self.assertEqual(r.family, reported)

    def test_study_block_without_handin_methods_parses(self) -> None:
        raw = {
            "id": "a-1",
            "kind": "study_block",
            "title": "Revise",
            "subject": "math",
            "work_type": "paper",
            "start_after": "2026-12-01T13:00:00Z",
            "due_by": "2026-12-01T14:00:00Z",
            "expected_minutes": 45,
            "allow_late": False,
        }
        item = AssignmentItem.model_validate_json(json.dumps(raw))
        self.assertEqual(item.handin_methods, ())
        homework = {**raw, "kind": "homework"}
        with self.assertRaises(ValidationError):
            AssignmentItem.model_validate_json(json.dumps(homework))

    def test_reported_containers_may_be_dropped(self) -> None:
        r = AssignmentsReported.model_validate_json('{"version": 1}')
        self.assertEqual(r.states, {})
        self.assertEqual(r.seen, {})

    def test_settings_defaults(self) -> None:
        d = SettingsDesired(config_version=1)
        self.assertIsNone(d.family)
        self.assertIsNone(d.comfort_proposal)
        r = SettingsReported(config_version=1)
        self.assertEqual(r.self_sharing, {})
        pairing = ReportedPairing(code_hash="abc", expires_at=T0)
        self.assertEqual(SettingsReported(config_version=1, pairing=pairing).pairing, pairing)

    def test_shadow_budget(self) -> None:
        doc = make_doc(tuple(make_item(n) for n in range(20)))
        size = len(doc.model_dump_json().encode())
        self.assertLessEqual(size, 7000, size)
        self.assertTrue(assignments_shadow_fits(doc))
        too_many = make_doc(tuple(make_item(n) for n in range(21)))
        self.assertFalse(assignments_shadow_fits(too_many))

    def test_shadow_budget_checks_bytes(self) -> None:
        items = tuple(make_item(n, subject="s" * 40) for n in range(20))
        cancelled = tuple(f"a-{n:04d}" for n in range(1000, 1100))
        doc = make_doc(items, cancelled=cancelled)
        self.assertLessEqual(len(doc.items), 20)
        self.assertGreater(len(doc.model_dump_json().encode()), 7000)
        self.assertFalse(assignments_shadow_fits(doc))

    def test_item_rules_match_assignment(self) -> None:
        bad: list[dict[str, Any]] = [
            {"title": ""},
            {"title": "t" * 81},
            {"subject": ""},
            {"subject": "s" * 41},
            {"expected_minutes": 4},
            {"expected_minutes": 241},
            {"due_by": T0},
            {"handin_methods": ()},
            {"handin_methods": (HandinMethod.photo, HandinMethod.photo)},
            {"handin_default": HandinMethod.file},
            {"kind": AssignmentKind.study_block},
        ]
        for overrides in bad:
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                make_item(**overrides)
        block = make_item(
            kind=AssignmentKind.study_block, handin_methods=(), handin_default=None
        )
        self.assertIs(block.kind, AssignmentKind.study_block)

    def test_redo_needs_due_by(self) -> None:
        with self.assertRaises(ValidationError):
            Decision(action="REDO", due_by=None, note=None)
        Decision(action="REDO", due_by=T0, note="again")

    def test_accept_has_no_due_by(self) -> None:
        Decision(action="ACCEPT", due_by=None, note=None)
        with self.assertRaises(ValidationError):
            Decision(action="ACCEPT", due_by=T0, note=None)

    def test_decision_note_limit(self) -> None:
        Decision(action="ACCEPT", due_by=None, note="n" * 140)
        with self.assertRaises(ValidationError):
            Decision(action="ACCEPT", due_by=None, note="n" * 141)


class CommandTests(unittest.TestCase):
    def test_nudge_needs_message(self) -> None:
        make_command(kind=CommandKind.nudge, message="Sit up")
        for message in (None, "", "m" * 81):
            with self.subTest(message=message), self.assertRaises(ValidationError):
                make_command(kind=CommandKind.nudge, message=message)

    def test_other_kinds_have_no_message(self) -> None:
        for kind in (CommandKind.capture_now, CommandKind.calibrate_posture):
            make_command(kind=kind, message=None)
            with self.subTest(kind=kind), self.assertRaises(ValidationError):
                make_command(kind=kind, message="hello")

    def test_expiry_after_issue(self) -> None:
        with self.assertRaises(ValidationError):
            make_command(expires_at=T0)

    def test_enums_and_ack(self) -> None:
        self.assertEqual(
            {k.value for k in CommandKind}, {"nudge", "capture_now", "calibrate_posture"}
        )
        self.assertEqual(
            {s.value for s in AckStatus},
            {"done", "expired", "not_in_assignment", "rate_limited", "rejected"},
        )
        ack = CommandAck(cmd_id="cmd-1", status=AckStatus.done, at=T0, check_id=None)
        self.assertIsNone(ack.check_id)


if __name__ == "__main__":
    unittest.main()
