import json
import unittest
from datetime import timedelta

from parentsense_contracts.family import AgeProfile, default_rules
from parentsense_contracts.shadow import AssignmentItem, AssignmentsDesired, Decision, SettingsDesired

from backend.parentsense.cloud.shadows import ShadowSync
from backend.parentsense.family import FamilyRulesStore

from tests.test_ps_lifecycle import DUE, S, T0, LifecycleCase, make


class FakeShadowBridge:
    def __init__(self):
        self.subscriptions = {}
        self.connected = []
        self.published = []

    def subscribe(self, topic, handler):
        self.subscriptions[topic] = handler

    def on_connect(self, handler):
        self.connected.append(handler)

    def publish_now(self, topic, payload, qos):
        self.published.append((topic, payload, qos))

    def deliver(self, topic, document):
        self.subscriptions[topic](topic, json.dumps(document).encode())


def item(assignment_id="a1", **updates):
    assignment = make(assignment_id, **updates)
    fields = assignment.model_dump(include=set(AssignmentItem.model_fields) - {"id"})
    return AssignmentItem(id=assignment_id, **fields)


class ShadowTest(LifecycleCase):
    def setUp(self):
        super().setUp()
        self.bridge = FakeShadowBridge()
        self.rules = FamilyRulesStore(self.store)
        self.sync = ShadowSync(self.bridge, self.manager, self.rules, "desk001", now=lambda: T0)
        self.settings = "$aws/things/desk001/shadow/name/settings"
        self.assignments = "$aws/things/desk001/shadow/name/assignments"
        self.sync.apply_settings(SettingsDesired(config_version=1, household_id="hh1", student_id="s1"), T0)

    def test_cancel_active_closes_window(self):
        self.add(make())
        self.manager.start("a1", T0)
        report = self.sync.apply_assignments(AssignmentsDesired(
            version=3, items=(), cancelled=("a1",),
        ), T0 + timedelta(minutes=2))
        self.assertEqual(report.version, 3)
        self.assertEqual(report.states["a1"], S.CANCELLED)
        summary = self.seen[-1].summary
        self.assertIsNotNone(summary)
        self.assertEqual(summary.end_state, S.CANCELLED)

    def test_active_edit_updates_due_without_changing_start(self):
        self.add(make())
        self.manager.start("a1", T0)
        later = DUE + timedelta(hours=1)
        edited = item(start_after=T0 + timedelta(minutes=15), due_by=later)
        self.sync.apply_assignments(AssignmentsDesired(version=2, items=(edited,)), T0)
        current = self.store.get("a1")
        self.assertEqual(current.start_after, T0)
        self.assertEqual(current.due_by, later)
        self.assertEqual(current.state, S.ACTIVE)
        self.assertEqual(current.created_by, "g1")

    def test_unknown_decision_is_reported(self):
        self.add(make())
        report = self.sync.apply_assignments(AssignmentsDesired(
            version=7, items=(), decisions={"missing": Decision(action="REDO", due_by=DUE)},
        ), T0)
        self.assertEqual(report.unknown, ["missing"])
        self.assertEqual(report.states, {"a1": S.SCHEDULED})
        self.assertEqual(self.seen, [])

    def test_family_rules_pending_survive_until_next_start(self):
        first = default_rules(AgeProfile.elementary)
        second = default_rules(AgeProfile.lower_secondary)
        self.rules.set(first)
        self.add(make("a1"), make("a2"))
        self.manager.start("a1", T0)
        desired = SettingsDesired(config_version=2, family=second)
        report = self.sync.apply_settings(desired, T0)
        self.assertEqual(report.config_version, 1)
        self.assertEqual(self.rules.get(), first)
        self.manager.pause("a1", T0)
        self.manager.resume("a1", T0)
        self.assertEqual(self.rules.get(), first)
        self.manager.finish("a1", T0)
        self.sync.apply_settings(desired, T0)
        self.assertEqual(self.rules.get(), first)
        self.manager.start("a2", T0)
        self.assertEqual(self.rules.get(), second)
        self.assertEqual(self.store.get_kv("family_rules"), second.model_dump_json())

    def test_delta_gets_full_document_and_skips_only_invalid_item(self):
        self.sync.start()
        for connect in self.bridge.connected:
            connect()
        self.assertEqual({t for t, _, _ in self.bridge.published}, {
            f"{self.settings}/get", f"{self.assignments}/get",
        })
        self.bridge.published.clear()
        self.bridge.deliver(f"{self.assignments}/update/delta", {"state": {"version": 4}})
        self.assertEqual(self.bridge.published, [(f"{self.assignments}/get", b"", 1)])
        self.assertIsNone(self.store.get("a1"))
        valid = item().model_dump(mode="json")
        valid.pop("handin_default")
        desired = {"version": 4, "items": [{"id": "broken"}, valid]}
        self.bridge.deliver(f"{self.assignments}/get/accepted", {"state": {"desired": desired}})
        topic, payload, qos = self.bridge.published[-1]
        self.assertEqual((topic, qos), (f"{self.assignments}/update", 1))
        report = json.loads(payload)["state"]["reported"]
        self.assertEqual(report["invalid"], ["items[0]"])
        self.assertEqual(report["states"], {"a1": "SCHEDULED"})
        self.assertEqual(report["version"], 4)
        self.assertIsNone(self.store.get("broken"))
        self.bridge.published.clear()
        self.bridge.deliver(f"{self.assignments}/get/accepted", {"state": {"desired": desired, "reported": report}})
        self.assertEqual(self.bridge.published, [])

    def test_repeated_version_does_not_reapply_edits(self):
        first = AssignmentsDesired(version=2, items=(item(),))
        self.sync.apply_assignments(first, T0)
        new = AssignmentsDesired(version=3, items=(item(title="Updated"),))
        self.sync.apply_assignments(new, T0)
        self.sync.apply_assignments(first, T0)
        self.assertEqual(self.store.get("a1").title, "Updated")
