"""Family settings stored with WP03's local assignment state."""

from __future__ import annotations

import logging

from parentsense_contracts.family import FamilyRules
from parentsense_contracts.shadow import SettingsDesired
from pydantic import TypeAdapter, ValidationError

from .store import AssignmentStore

_log = logging.getLogger(__name__)
_PAIR = TypeAdapter(tuple[str, str])
_SHARES = TypeAdapter(dict[str, bool])


class FamilyRulesStore:
    def __init__(self, store: AssignmentStore) -> None:
        self.store = store

    def get(self) -> FamilyRules | None:
        raw = self.store.get_kv("family_rules")
        if raw is not None:
            try:
                return FamilyRules.model_validate_json(raw)
            except ValidationError:
                _log.warning("stored family rules are invalid")
        return None

    def set(self, rules: FamilyRules) -> None:
        self.store.set_kv("family_rules", rules.model_dump_json())

    def paired(self) -> tuple[str, str] | None:
        raw = self.store.get_kv("pairing_identity")
        return None if raw is None else _PAIR.validate_json(raw, strict=True)

    def set_pairing(self, household_id: str, student_id: str) -> None:
        self.store.set_kv("pairing_identity", _PAIR.dump_json((household_id, student_id)).decode())

    def sharing(self) -> tuple[bool, dict[str, bool]]:
        paused = (self.store.get_kv("sharing_paused") or "").strip().lower() in {"true", "1"}
        raw = self.store.get_kv("self_sharing")
        try:
            return paused, _SHARES.validate_json(raw, strict=True) if raw else {}
        except ValidationError:
            return paused, {}

    def config_version(self) -> int:
        return int(self.store.get_kv("family_config_version") or "0")

    def stage(self, desired: SettingsDesired) -> None:
        self.store.set_kv("family_rules_pending", desired.model_dump_json())

    def apply(self, desired: SettingsDesired) -> None:
        if desired.family is not None:
            self.set(desired.family)
        self.store.set_kv("family_config_version", str(desired.config_version))
        self.store.set_kv("family_rules_pending", "")

    def pending(self) -> SettingsDesired | None:
        raw = self.store.get_kv("family_rules_pending")
        return SettingsDesired.model_validate_json(raw) if raw else None

    def apply_pending(self) -> bool:
        desired = self.pending()
        if desired is None:
            return False
        self.apply(desired)
        return True
