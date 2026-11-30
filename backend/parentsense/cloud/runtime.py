"""Connect the edge's durable assignment journal and live producers to MQTT."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from threading import Event, Thread

from parentsense_contracts.mqtt import Source, device_topic

from ...config import ParentSenseCloudConfig
from ..family import FamilyRulesStore
from ..lifecycle import AssignmentManager
from ..types import Transition
from .bridge import CloudBridge
from .commands import CommandRouter
from .outbox import Outbox
from .publishers import Publishers
from .shadows import ShadowSync
from .sharing import SharingFilter

_log = logging.getLogger(__name__)


class CloudRuntime:
    def __init__(
        self, config: ParentSenseCloudConfig, db_path: Path, manager: AssignmentManager,
        rules: FamilyRulesStore, *, now: Callable[[], datetime], source: Callable[[], Source], dev: bool,
    ) -> None:
        self._rules = rules
        self._source = source
        self._ordinals: dict[str, int] = {}
        self.outbox = Outbox(db_path)
        self.sharing = SharingFilter()
        self.publishers = Publishers(self.outbox, self.sharing, config.thing_id, source())
        self.bridge = CloudBridge(
            endpoint=config.endpoint, thing_id=config.thing_id, cert_dir=config.cert_dir, outbox=self.outbox,
        )
        self.shadows = ShadowSync(self.bridge, manager, rules, config.thing_id, now=now)
        self.commands = CommandRouter(self.outbox, config.thing_id)

        def handle_command(_topic: str, raw: bytes) -> None:
            self.commands.handle(raw, now())

        self.bridge.subscribe(device_topic(config.thing_id, "cmd"), handle_command)
        self._stop = Event()
        self._writer = Thread(target=self._write, name="parentsense-outbox", daemon=True)

        # Rehydrate transitions lost between the manager's commit and the outbox worker.
        for assignment in manager.list():
            assignment_id = assignment.assignment_id
            transitions = rules.store.transitions(assignment_id)
            self._ordinals[assignment_id] = len(transitions)
            cursor = self.outbox.transition_cursor(assignment_id)
            for ordinal, transition in enumerate(transitions[cursor:], start=cursor + 1):
                self.publishers.on_transition(transition, source="simulator" if dev else "hardware", ordinal=ordinal)
        manager.on_transition(self._on_transition)

    def start(self) -> None:
        self.shadows.start()
        self._writer.start()
        self.bridge.start()

    def close(self) -> None:
        self.bridge.stop()
        self._stop.set()
        if self._writer.ident is not None:
            self._writer.join()
        self.outbox.close()

    def _on_transition(self, transition: Transition) -> None:
        assignment_id = transition.assignment_id
        ordinal = self._ordinals.get(assignment_id, 0) + 1
        self._ordinals[assignment_id] = ordinal
        self.publishers.on_transition(transition, source=self._source(), ordinal=ordinal)

    def _transition_clock(self, transition: Transition) -> bool:
        snapshot = self._rules.store.load_ledger(transition.assignment_id, transition.attempt)
        if snapshot is None:
            return transition.reason == "due_by"
        return not snapshot[0].clock_unsynced

    def _write(self) -> None:
        while True:
            try:
                self.publishers.flush(self._transition_clock)
            except sqlite3.Error:
                _log.exception("could not persist ParentSense outbox entries")
            if self._stop.wait(0.1):
                # Drain work queued since the last pass before closing SQLite.
                try:
                    self.publishers.flush(self._transition_clock)
                except sqlite3.Error:
                    _log.exception("could not finish persisting ParentSense outbox entries")
                return
