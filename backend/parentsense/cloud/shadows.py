"""Read full named Shadows on connect and on delta, and report applied edge state."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import datetime
from threading import Lock
from typing import cast

from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.shadow import (
    AssignmentItem,
    AssignmentsDesired,
    AssignmentsReported,
    Decision,
    PairingReport,
    ReportedFamilyRules,
    SettingsDesired,
    SettingsReported,
)
from pydantic import Field, ValidationError

from ..._narrow import json_object
from ..family import FamilyRulesStore
from ..lifecycle import AssignmentConflict, AssignmentManager, AssignmentNotFound
from ..types import Transition
from .bridge import CloudBridge

_log = logging.getLogger(__name__)
_LOCKING = frozenset({AssignmentState.ACTIVE, AssignmentState.PAUSED, AssignmentState.HANDIN_PENDING})
_ASSIGNMENTS_KEY = "assignments_shadow_sync"


class AssignmentsUpdate(AssignmentsReported):
    unknown: list[str] = Field(default_factory=list[str])
    invalid: list[str] = Field(default_factory=list[str])


def _without_null_attributes(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: _without_null_attributes(child)
            for key, child in cast(dict[str, object], value).items()
            if child is not None
        }
    if isinstance(value, list):
        return [_without_null_attributes(child) for child in cast(list[object], value)]
    return value


def _parse_assignments(raw: dict[str, object]) -> tuple[AssignmentsDesired, list[str]]:
    clean = raw.copy()
    invalid: list[str] = []
    for key, model in (("items", AssignmentItem), ("decisions", Decision), ("cancelled", None)):
        value = clean.get(key, {} if key == "decisions" else [])
        if key == "decisions" and isinstance(value, dict):
            entries = cast(dict[str, object], value).items()
        elif key != "decisions" and isinstance(value, list):
            entries = ((str(index), entry) for index, entry in enumerate(cast(list[object], value)))
        else:
            invalid.append(key)
            entries = ()

        valid: dict[str, object] = {}
        for index, entry in entries:
            try:
                if model is not None:
                    model.model_validate_json(json.dumps(entry))
                elif not isinstance(entry, str):
                    raise ValueError("expected an assignment id")
            except ValueError:
                invalid.append(f"{key}[{index}]")
                continue
            valid[index] = entry
        clean[key] = valid if key == "decisions" else list(valid.values())
    return AssignmentsDesired.model_validate_json(json.dumps(clean)), invalid


class ShadowSync:
    def __init__(
        self, bridge: CloudBridge, manager: AssignmentManager, rules: FamilyRulesStore,
        thing_id: str, *, now: Callable[[], datetime] | None = None,
    ) -> None:
        self._bridge = bridge
        self._manager = manager
        self._rules = rules
        self._thing_id = thing_id
        self._now = now
        self._settings = f"$aws/things/{thing_id}/shadow/name/settings"
        self._assignments = f"$aws/things/{thing_id}/shadow/name/assignments"
        self._rules_lock = Lock()
        self._running = {a.assignment_id for a in manager.list() if a.state in _LOCKING}
        self._started = False
        # Asks for an assignment's description; set by the runtime. It must never block or raise.
        self.on_brief: Callable[[str], None] | None = None
        manager.on_transition(self._transition)

    def start(self) -> None:
        if self._started:
            return
        if self._now is None:
            from ..runtime import ParentSenseRuntime
            self._now = ParentSenseRuntime.now
        self._started = True
        for name in (self._settings, self._assignments):
            self._bridge.subscribe(f"{name}/update/delta", self._delta)
            self._bridge.subscribe(f"{name}/get/accepted", self._accepted)
        self._bridge.on_connect(self._get_both)

    def _get_both(self) -> None:
        self._get(self._settings)
        self._get(self._assignments)

    def _get(self, name: str) -> None:
        self._bridge.publish_now(f"{name}/get", b"", 1)

    def _delta(self, topic: str, raw: bytes) -> None:
        self._get(topic.removesuffix("/update/delta"))

    def _accepted(self, topic: str, raw: bytes) -> None:
        now = self._now
        assert now is not None
        try:
            doc = json_object(json.loads(raw))
            state = json_object(doc.get("state")) if doc is not None else None
            if state is None:
                return
            desired = json_object(_without_null_attributes(state.get("desired")))
            if desired is None:
                return
            name = topic.removesuffix("/get/accepted")
            if name == self._settings:
                before = self._rules.paired()
                report = self.apply_settings(SettingsDesired.model_validate_json(json.dumps(desired)), now())
                fields = report.model_dump(mode="json", exclude_none=True)
                if report.paired:
                    fields["pairing"] = None  # Remove the one-time code from the stored Shadow.
                if before is None and report.paired:
                    self._get(self._assignments)
            else:
                parsed, invalid = _parse_assignments(desired)
                fields = self._apply_assignments(parsed, now(), invalid).model_dump(mode="json")
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError):
            _log.warning("ignored an invalid ParentSense Shadow document")
            return
        previous = json_object(state.get("reported")) or {}
        if any(previous.get(key, v if v in ({}, []) else None) != v for key, v in fields.items()):
            self._report(name, fields)

    def _report(self, name: str, fields: dict[str, object]) -> None:
        self._bridge.publish_now(
            f"{name}/update", json.dumps({"state": {"reported": fields}}, ensure_ascii=False).encode(), 1,
        )

    def apply_settings(self, desired: SettingsDesired, now: datetime) -> SettingsReported:
        with self._rules_lock:
            applied = self._rules.config_version()
            pending = self._rules.pending()
            if desired.config_version >= applied:
                if desired.household_id and desired.student_id:
                    self._rules.set_pairing(desired.household_id, desired.student_id)
                if pending is None or desired.config_version > pending.config_version:
                    family = self._rules.get()
                    if desired.family is not None and desired.family != family and self._running:
                        self._rules.stage(desired)
                    else:
                        self._rules.apply(desired)
            family = self._rules.get()
            paused, shares = self._rules.sharing()
            return SettingsReported(
                config_version=self._rules.config_version(),
                family=ReportedFamilyRules.from_rules(family) if family else None,
                self_sharing=shares, sharing_paused=paused, paired=self._rules.paired() is not None,
            )

    def _transition(self, transition: Transition) -> None:
        start = (
            transition.from_state is AssignmentState.SCHEDULED
            and transition.to_state is AssignmentState.ACTIVE
        )
        with self._rules_lock:
            if transition.to_state in _LOCKING:
                self._running.add(transition.assignment_id)
            else:
                self._running.discard(transition.assignment_id)
            changed = start and self._rules.apply_pending()
        if self._started:
            if changed:
                self._get(self._settings)
            self._get(self._assignments)

    def apply_assignments(self, desired: AssignmentsDesired, now: datetime) -> AssignmentsUpdate:
        return self._apply_assignments(desired, now, [])

    def _apply_assignments(
        self, desired: AssignmentsDesired, now: datetime, invalid: list[str],
    ) -> AssignmentsUpdate:
        raw = self._rules.store.get_kv(_ASSIGNMENTS_KEY)
        previous = AssignmentsUpdate.model_validate_json(raw) if raw else None
        if previous is not None and desired.version <= previous.version:
            return self._assignments_report(previous.version, previous.unknown, previous.invalid)

        identity = self._rules.paired()
        if identity is None and desired.items:
            return self._assignments_report(
                previous.version if previous is not None else 0, [], [*invalid, "pairing_required"],
            )

        known = {a.assignment_id: a for a in self._manager.list()}
        for item in desired.items:
            assert identity is not None
            local = known.get(item.id)
            body = item.model_dump(exclude={"id"})
            try:
                assignment = Assignment.model_validate(dict(
                    body, assignment_id=item.id, thing_id=self._thing_id,
                    household_id=identity[0], student_id=identity[1],
                    created_by=local.created_by if local is not None else "cloud",
                ))
                known[item.id] = self._manager.upsert_from_cloud(assignment)
            except (AssignmentConflict, ValidationError):
                invalid.append(f"items[{item.id}]")
                continue
            # The description is not in the Shadow, so a description-only edit leaves the item unchanged.
            # Only a SCHEDULED assignment can be edited that way, so ask again for those on every new version.
            if local is None or local != known[item.id] or local.state is AssignmentState.SCHEDULED:
                self._ask_for_brief(item.id)

        unknown: set[str] = set()
        for assignment_id in desired.cancelled:
            try:
                if assignment_id not in known or known[assignment_id].state is not AssignmentState.CANCELLED:
                    self._manager.cancel(assignment_id, now)
            except AssignmentNotFound:
                unknown.add(assignment_id)
            except AssignmentConflict:
                invalid.append(f"cancelled[{assignment_id}]")
        for assignment_id, decision in desired.decisions.items():
            try:
                self._manager.apply_decision(assignment_id, decision, now)
            except AssignmentNotFound:
                unknown.add(assignment_id)
            except AssignmentConflict:
                invalid.append(f"decisions[{assignment_id}]")

        if invalid:
            _log.warning("skipped %d invalid ParentSense Shadow entries", len(invalid))
        report = self._assignments_report(desired.version, sorted(unknown), invalid)
        self._rules.store.set_kv(
            _ASSIGNMENTS_KEY, report.model_dump_json(include={"version", "unknown", "invalid"}),
        )
        return report

    def _ask_for_brief(self, assignment_id: str) -> None:
        request = self.on_brief
        if request is None:
            return
        try:
            request(assignment_id)
        except Exception:
            _log.exception("could not queue the assignment brief fetch")

    def _assignments_report(self, version: int, unknown: list[str], invalid: list[str]) -> AssignmentsUpdate:
        assignments = self._manager.list()
        return AssignmentsUpdate(
            version=version, states={a.assignment_id: a.state for a in assignments},
            seen={a.assignment_id: a.seen_at for a in assignments if a.seen_at is not None},
            unknown=unknown, invalid=invalid,
        )

    def report_pairing(self, code_hash: str, expires_at: datetime) -> None:
        pairing = PairingReport(code_hash=code_hash, expires_at=expires_at)
        self._report(self._settings, {"pairing": pairing.model_dump(mode="json"), "paired": False})
