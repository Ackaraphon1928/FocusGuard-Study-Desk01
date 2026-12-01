"""The ParentSense runtime: the only ParentSense code that reads the clock.

``ParentSenseRuntime`` owns the assignment store, manager, window lock and Console PIN. The
backend's runtime loop calls ``tick`` about every 0.25 s; the ledger wants one tick per second, so
``tick`` feeds the manager once per new whole second of wall time (ruling R35).
"""

from __future__ import annotations

import logging
import math
import random
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Final, cast

from fastapi import APIRouter
from parentsense_contracts.assignment import TERMINAL_STATES, Assignment, AssignmentKind, AssignmentState
from parentsense_contracts.cmd import CommandKind
from parentsense_contracts.family import EvidencePhotoRules, FamilyRules
from parentsense_contracts.ledger import LedgerCategory, LedgerTotals
from parentsense_contracts.mqtt import Source, device_topic

from ..config import parentsense_cloud_config, parentsense_fixture
from ..engine import FocusGuardEngine
from ..events import EventType
from ..models import RuntimeState
from ..storage import Store
from .activity.constants import VERDICT_FRESH
from .activity.enforcement import EnforcementPolicy
from .activity.scheduler import CheckScheduler
from .activity.service import ActivityService
from .activity.wiring import vision_client_from_env
from .api import build_router
from .clock import ClockStatus
from .cloud.briefs import BriefSync
from .cloud.publishers import PublishContext
from .cloud.handlers import capture_now_handler, nudge_handler
from .cloud.runtime import CloudRuntime
from .cloud.sharing import SharingFilter
from .evidence.capture import EvidenceCapture
from .evidence.observer import EvidenceActivityRouter, EvidenceObserver
from .family import FamilyRulesStore
from .handin.manager import HandinManager
from .handin.sync import HandinSync, upload_client_from_env
from .inputs import LedgerInput, camera_dark, ledger_input_from_state
from .ledger import EvidenceLedger
from .lifecycle import AssignmentManager, AssignmentNotFound
from .lock import WindowLock
from .pin import AdminSessions, PinStore
from .store import AssignmentStore, bangkok_today, load_fixture
from .summary import conditions_from_store
from .uploads.queue import UploadQueue
from .views import AssignmentView, CheckStatus, GuardianView, LedgerView, LiveStatus, NudgeView, PairingView

if TYPE_CHECKING:
    from ..vision.contract import BGRImage
    from ..vision.service import DeskFrame

__all__ = ["ParentSenseRuntime"]

_log = logging.getLogger(__name__)
_MAX_CATCH_UP: Final = 60  # seconds of stall to replay; a bigger gap is a clock jump
_SECOND: Final = timedelta(seconds=1)
_SWITCH_RETRY: Final = timedelta(seconds=5)  # between attempts to move a running assignment onto hardware
_PAIRING_ALPHABET: Final = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_PAIRING_TTL: Final = timedelta(minutes=10)


class ParentSenseRuntime:
    def __init__(
        self,
        *,
        db_path: Path | str,
        engine: FocusGuardEngine,
        store: Store,
        clock: ClockStatus,
        dev: bool,
        state: Callable[[], RuntimeState] | None = None,
        switch_mode: Callable[[str], Awaitable[object]] | None = None,
        preview_off: Callable[[], Awaitable[object]] | None = None,
        desk: Callable[[], DeskFrame | None] | None = None,
        hold_pan: Callable[[], None] | None = None,
        release_pan: Callable[[], None] | None = None,
        handin_frame: Callable[[], BGRImage | None] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._dev = dev
        self._switch_mode = switch_mode
        self._preview_off = preview_off
        self._desk: Callable[[], DeskFrame | None] = desk or (lambda: None)
        # Without the backend's runtime the engine's own state is used; it has no chair or camera
        # sections, which the ledger input reads as "no usable reading".
        self._state = state or (lambda: cast(RuntimeState, engine.state(time.time())))
        self._store = AssignmentStore(db_path, now=self.now)
        self._family = FamilyRulesStore(self._store)
        self._pairing: tuple[str, datetime] | None = None
        self._manager = AssignmentManager(self._store, clock, conditions=conditions_from_store(store))
        self.handin_frame: Callable[[], BGRImage | None] = handin_frame or (lambda: None)
        self._lock = WindowLock(self._manager)
        self._pins = PinStore(self._store)
        self._sessions = AdminSessions()
        self._last_fed = math.floor(time.time())
        self._closed = False
        self._switch_tried: datetime | None = None  # the last attempt to leave demo mode in a window
        self._manager.recover(self.now())
        # Ledger labels never precede what a recovered ledger already holds, even when the clock
        # came back behind the checkpoint.
        self._last_at: datetime | None = self._manager.horizon()
        # A recovered running assignment starts a window like any other: no camera preview in it.
        self._preview_pending = self._manager.active() is not None
        fixture = parentsense_fixture()
        if fixture is not None:
            loaded = load_fixture(self._store, fixture, today=bangkok_today(self.now()))
            _log.info("loaded %d new demo assignments from %s", loaded, fixture)
        self.cloud: CloudRuntime | None = None
        vision = None
        upload_client = None
        thing_id = ""
        try:
            cloud_config = parentsense_cloud_config()
        except ValueError as exc:
            _log.warning("ParentSense cloud bridge disabled: %s", exc)
        else:
            if cloud_config is not None:
                thing_id = cloud_config.thing_id
                self.cloud = CloudRuntime(
                    cloud_config, Path(db_path), self._manager, self._family,
                    now=self.now, source=self._source, dev=dev,
                )
                vision = vision_client_from_env(cloud_config, self.now)
                upload_client = upload_client_from_env(cloud_config, self.now)
        self._temporary_queue = TemporaryDirectory() if str(db_path) == ":memory:" else None
        data_dir = Path(self._temporary_queue.name) if self._temporary_queue else Path(db_path).parent
        queue = UploadQueue(data_dir / "parentsense" / "queue", upload_client, thing_id)
        self.handin_sync = HandinSync(self._manager, queue, thing_id)
        self.briefs = BriefSync(self._store, upload_client, thing_id)
        if self.cloud is not None:
            self.cloud.shadows.on_brief = self.briefs.request
        self.handin_sync.recover(self.now())
        self.handin = HandinManager(
            self._manager, sync=self.handin_sync,
            hold_pan=hold_pan or (lambda: None), release=release_pan or (lambda: None),
        )
        if self.cloud is not None:
            self.cloud.bridge.subscribe(device_topic(thing_id, "handin/result"), self.handin_sync.accept_wire)
        self.evidence = EvidenceCapture(queue=queue, now=self.now)
        self._evidence_observer = EvidenceObserver(
            self.evidence, self._manager, self._store, rules=self._evidence_rules, desk=self._desk,
            capturing=self.handin.capturing, hardware=lambda: self._engine.mode == "hardware",
        )
        self._manager.on_transition(self._evidence_observer.on_transition)
        self._engine.add_sink(self._evidence_observer)
        # Activity checks work without the cloud bridge: tier 3 is then unavailable (spec 5.6).
        scheduler = CheckScheduler(rules=self._family.get, rng=rng or random.Random())
        self.activity = ActivityService(
            scheduler=scheduler, vision=vision, desk=self._evidence_observer.check_frame,
            hint_desk=self._desk, manager=self._manager, rules=self._family.get,
            now=self.now,
            router=EvidenceActivityRouter(
                self._evidence_observer,
                engine=engine, manager=self._manager, scheduler=scheduler, enforcement=EnforcementPolicy(
                    rules=self._family.get, active=self._assignment_active, emit=self._enforcement_alert,
                ),
                publishers=self.cloud.publishers if self.cloud is not None else None,
                context=self._publish_context,
            ),
        )

        self._latest_nudge: NudgeView | None = None
        if self.cloud is not None:
            self.cloud.commands.register(CommandKind.nudge, nudge_handler(self._manager, self._guardian_nudge))
            self.cloud.commands.register(CommandKind.capture_now, capture_now_handler(self._manager, self.activity, self._state))

    def _guardian_nudge(self, message: str, at: datetime) -> None:
        self._latest_nudge = NudgeView(message=message, at=at)
        self._engine.emit_event(EventType.GUARDIAN_NUDGE, message, at.timestamp(), beep=True, beep_pattern="nudge")

    def latest_nudge(self) -> NudgeView | None:
        return self._latest_nudge

    def _evidence_rules(self) -> EvidencePhotoRules:
        family = self._family.get()
        return family.evidence_photos if family is not None else EvidencePhotoRules()

    def _assignment_active(self) -> bool:
        running = self._manager.active()
        return running is not None and running.state is AssignmentState.ACTIVE

    def _enforcement_alert(self, message: str, now: datetime) -> None:
        """The guardian's alert: a warning event for the Console, and the buzzer's three beeps."""
        self._engine.emit_event(
            EventType.ENFORCEMENT_ALERT, message, now.timestamp(), "warning", beep=True, beep_pattern="enforcement",
        )

    # -- parts ------------------------------------------------------------------------------

    @property
    def manager(self) -> AssignmentManager:
        return self._manager

    @property
    def lock(self) -> WindowLock:
        return self._lock

    @property
    def pins(self) -> PinStore:
        return self._pins

    @property
    def sessions(self) -> AdminSessions:
        return self._sessions

    @property
    def store(self) -> AssignmentStore:
        return self._store

    def router(self) -> APIRouter:
        return build_router()

    def start_cloud(self) -> None:
        self._evidence_observer.start()
        if self.cloud is not None:
            self.handin_sync.start(self.now)
            self.briefs.start(a.assignment_id for a in self._manager.list() if a.state not in TERMINAL_STATES)
            self.cloud.start()

    def _source(self) -> Source:
        return "simulator" if self._engine.mode == "demo" else "hardware"

    def close(self) -> None:
        """Checkpoint the running ledgers (a clean shutdown drops no seconds), then close the store."""
        if self._closed:
            return
        self._closed = True
        self.handin.close()
        self.activity.close()
        self._evidence_observer.close()
        if self.cloud is not None:
            self.cloud.close()
        self.handin_sync.close()
        self.briefs.close()
        if self._temporary_queue is not None:
            self._temporary_queue.cleanup()
        try:
            self._manager.checkpoint_running(self.now())
        except Exception:
            _log.exception("final ledger checkpoint failed")
        self._store.close()

    @staticmethod
    def now() -> datetime:
        return datetime.fromtimestamp(time.time(), UTC)

    # -- the tick ---------------------------------------------------------------------------

    async def tick(self, now: datetime) -> None:
        """Feed the manager once per new whole second; see the module docstring."""
        await self._keep_on_hardware(now)
        if self._preview_pending:
            await self._try_preview_off()
        wall = math.floor(now.timestamp())
        gap = wall - self._last_fed
        if gap == 0:
            return
        if 0 < gap <= _MAX_CATCH_UP:
            seconds = list(range(self._last_fed + 1, wall + 1))
        else:
            _log.warning("wall clock jumped by %d s; feeding one second", gap)
            seconds = [wall]
        state = self._state()
        self._evidence_observer.on_posture(state["sensors"]["posture"])
        inp = self._ledger_input(state)
        for second in seconds:
            at = datetime.fromtimestamp(second, UTC)
            if self._last_at is not None and at <= self._last_at:
                at = self._last_at + _SECOND  # labels never collide or go backwards
            transitions = self._manager.tick(at, inp)
            self._last_at = at
            self._last_fed = second  # per second: a failure later in a catch-up drops nothing
            if any(t.reason == "auto_start" for t in transitions):
                await self._try_hardware(now)
                self._preview_pending = True
                await self._try_preview_off()
        try:
            self.activity.tick(now, state)
        except Exception:
            _log.exception("activity check scheduling failed; retrying next tick")
        if self.cloud is not None:
            if state["mode"] != self._engine.mode:
                state = self._state()
            self.cloud.publishers.on_tick(now, state, self._publish_context())

    def _publish_context(self) -> PublishContext:
        assignment = self._manager.locking()
        paused, shares = self._family.sharing()
        source = self._source()
        return PublishContext(
            assignment_id=assignment.assignment_id if assignment else None,
            attempt=assignment.attempt if assignment else None,
            in_assignment=assignment is not None,
            paused=assignment is not None and assignment.state is not AssignmentState.ACTIVE,
            clock_synced=self._clock.synced(), self_sharing=shares,
            sharing_paused=paused or (source == "simulator" and not self._dev), source=source,
        )

    def _ledger_input(self, state: RuntimeState) -> LedgerInput:
        """The ledger's per-second input; a dark frame while the chair is occupied is ``camera_dark``."""
        inp = ledger_input_from_state(state)
        desk = self._desk()
        return replace(inp, camera_dark=camera_dark(None if desk is None else desk.luma, inp.chair_occupied))

    # -- checks -----------------------------------------------------------------------------

    def check_now(self) -> CheckStatus:
        """``POST /api/checks/now``: the student's "Check now" (T5)."""
        return self.activity.request_now(self.now(), self._state())

    def current_check(self) -> CheckStatus:
        return self.activity.status()

    async def ensure_hardware(self) -> None:
        """Outside a development build an assignment runs on hardware data, never the simulator
        (spec §3.3): leave demo mode through the runtime's own mode path (camera, chair, outputs)."""
        if not self._dev and self._engine.mode == "demo" and self._switch_mode is not None:
            _log.info("an assignment starts in demo mode; switching the desk to hardware")
            await self._switch_mode("hardware")

    async def _try_hardware(self, now: datetime) -> None:
        self._switch_tried = now
        try:
            await self.ensure_hardware()
        except Exception:
            _log.exception("could not switch the desk to hardware; retrying")

    async def _keep_on_hardware(self, now: datetime) -> None:
        """A running assignment never stays on simulator data (spec §3.3). A restart can resume one
        in demo mode, and a failed switch must be retried (``POST /api/mode`` is locked): try again
        at most once per ``_SWITCH_RETRY``."""
        if self._dev or self._switch_mode is None or self._engine.mode != "demo":
            return
        if self._switch_tried is not None and now - self._switch_tried < _SWITCH_RETRY:
            return
        if self._manager.active() is not None:
            await self._try_hardware(now)

    async def _try_preview_off(self) -> None:
        """The camera preview is off in a window (spec §3.3); a failure is retried on later ticks."""
        if self._preview_off is None or self._manager.active() is None:
            self._preview_pending = False
            return
        try:
            await self._preview_off()
            self._preview_pending = False
        except Exception:
            self._preview_pending = True
            _log.exception("could not turn the camera preview off; retrying")

    async def start(self, assignment_id: str) -> Assignment:
        """Start an assignment, first leaving demo mode when that is required."""
        known = self._store.get(assignment_id)
        if known is not None and known.state is AssignmentState.SCHEDULED:
            await self.ensure_hardware()
        started = self._manager.start(assignment_id, self.now())
        self._preview_pending = True
        await self._try_preview_off()
        return started

    # -- views ------------------------------------------------------------------------------

    def assignment_view(self, a: Assignment) -> AssignmentView:
        ledger = self._manager.ledger(a.assignment_id)
        totals = None if ledger is None else ledger.totals()
        current = None
        if ledger is not None and a.state in {AssignmentState.ACTIVE, AssignmentState.PAUSED}:
            current = self._live_status(a, ledger, totals)
        view = AssignmentView(**dict(a), ledger=totals, current=current)
        # The description is not in the Shadow item: the desk fetched it from the device API.
        return view.model_copy(update={"description": self.briefs.description(a.assignment_id) or a.description})

    def _live_status(self, a: Assignment, ledger: EvidenceLedger, totals: LedgerTotals | None) -> LiveStatus | None:
        live = ledger.live_status_at(self.now(), fresh_window=VERDICT_FRESH)
        if live is None or totals is None:
            return None
        counted = LedgerCategory.paused, LedgerCategory.offline
        elapsed = sum(seconds for category, seconds in totals.seconds.items() if category not in counted)
        if a.kind is AssignmentKind.study_block:
            remaining = max(0, a.expected_minutes * 60 - elapsed)
        else:
            remaining = max(0, int((a.due_by - self.now()).total_seconds()))
        if a.state is AssignmentState.ACTIVE:
            _, gate_reason = self.activity.gate(self._state())
        else:
            gate_reason = None
        return LiveStatus(
            category=live[0], reason=live[1], since=live[2],
            elapsed_seconds=elapsed, remaining_seconds=remaining, gate_reason=gate_reason,
        )

    def ledger_view(self, assignment_id: str) -> LedgerView:
        a = self._store.get(assignment_id)
        if a is None:
            raise AssignmentNotFound(assignment_id)
        ledger = self._manager.ledger(assignment_id) or EvidenceLedger(assignment_id, a.attempt, self.now())
        return LedgerView(
            assignment_id=assignment_id, attempt=ledger.attempt, totals=ledger.totals(),
            runs=ledger.runs(), provisional_seconds=ledger.provisional_seconds(),
        )

    def family_rules(self) -> FamilyRules | None:
        return self._family.get()

    def guardian_view(self) -> GuardianView:
        running = self._manager.active()
        locked = self._manager.locking()
        paused, shares = self._family.sharing()
        sharing = self.cloud.sharing if self.cloud is not None else SharingFilter()
        return GuardianView(
            rules=self.family_rules(),
            active=None if running is None else self.assignment_view(running),
            sharing_paused=paused,
            shares=sharing.guardian_lines(
                in_assignment=locked is not None, self_sharing=shares,
                sharing_paused=paused or (locked is not None and locked.state is not AssignmentState.ACTIVE)
                or (self.cloud is not None and self._source() == "simulator" and not self._dev),
            ),
        )

    def pairing_view(self, *, rotate: bool = False) -> PairingView:
        pin_set = self._pins.is_set()
        paired = self._family.paired() is not None
        code, expires_at = None, None
        if paired:
            self._pairing = None
        elif pin_set and self.cloud is not None:
            now = self.now()
            cached = self._pairing
            if cached is None or rotate or now >= cached[1]:
                while True:
                    chars = "".join(secrets.choice(_PAIRING_ALPHABET) for _ in range(8))
                    code = f"{chars[:4]}-{chars[4:]}"
                    if cached is None or code != cached[0]:
                        break
                expires_at = now + _PAIRING_TTL
                self.cloud.shadows.report_pairing(sha256(chars.encode()).hexdigest(), expires_at)
                self._pairing = (code, expires_at)
            else:
                code, expires_at = cached
        return PairingView(
            paired=paired, pin_set=pin_set, code=code, expires_at=expires_at,
            household_name=None, student_name=None,
        )
