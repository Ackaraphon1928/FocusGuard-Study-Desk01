"""Connect the durable hand-in queue and the assignment state machine."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Callable
from datetime import datetime
from queue import SimpleQueue
from threading import Event, RLock, Thread

from pydantic import ValidationError

from parentsense_contracts.assignment import AssignmentState, HandinMethod
from parentsense_contracts.mqtt import HandinResultMessage

from ...config import ParentSenseCloudConfig
from ..cloud.credentials import IotCredentials, device_api
from ..cloud.device_client import AuthenticatedClient
from ..lifecycle import AssignmentConflict, AssignmentManager, AssignmentNotFound
from ..uploads.queue import UploadItem, UploadQueue
from ..views import HandinView

_log = logging.getLogger(__name__)
_OVER = frozenset({AssignmentState.FINISHED, AssignmentState.OVERDUE, AssignmentState.CANCELLED, AssignmentState.ACCEPTED})
_REGION = re.compile(r"\.execute-api\.([a-z0-9-]+)\.amazonaws\.com")


def upload_client_from_env(config: ParentSenseCloudConfig, now: Callable[[], datetime]) -> AuthenticatedClient | None:
    url = os.getenv("PARENTSENSE_DEVICE_API_URL", "").strip()
    endpoint = os.getenv("PARENTSENSE_CREDENTIALS_ENDPOINT", "").strip()
    alias = os.getenv("PARENTSENSE_ROLE_ALIAS", "").strip()
    if not (url and endpoint and alias):
        return None
    try:
        credentials = IotCredentials(endpoint, alias, config.thing_id, config.cert_dir)
        match = _REGION.search(url)
        return device_api(url, credentials, region=match.group(1) if match else None, now=now)
    except ValueError:
        _log.warning("Hand-in uploads are waiting for valid device API settings")
        return None


class HandinSync:
    def __init__(self, assignments: AssignmentManager, queue: UploadQueue, thing_id: str) -> None:
        self._assignments = assignments
        self.queue = queue
        self._thing_id = thing_id
        self._lock = RLock()
        self._results: SimpleQueue[bytes] = SimpleQueue()
        self._stop = Event()
        self._worker: Thread | None = None

    def _waiting(self, item: UploadItem) -> bool:
        return any(
            a.assignment_id == item.view.assignment_id
            and a.attempt == item.attempt
            and a.state is AssignmentState.HANDIN_PENDING
            for a in self._assignments.list()
        )

    def _live(self) -> frozenset[str]:
        """Assignments whose journals must stay: any that is not finished, overdue, cancelled or accepted."""
        return frozenset(a.assignment_id for a in self._assignments.list() if a.state not in _OVER)

    def recover(self, now: datetime) -> None:
        for item in self.queue.items():
            if self._waiting(item):
                if item.view.verdict is not None:
                    self._assignments.handin_recorded(item.view.assignment_id, now)
            elif item.view.verdict is None:
                self.queue.discard(item.ref)

    def submit(
        self, view: HandinView, attempt: int, pages: tuple[bytes, ...], note: str | None, link: str | None,
    ) -> None:
        self.queue.put(UploadItem(view=view, attempt=attempt, sizes=tuple(map(len, pages)), note=note, link=link), pages)

    def get(self, ref: str) -> HandinView | None:
        try:
            item = self.queue.get(ref)
        except ValueError:
            return None
        if item is None:
            return None
        decision = self._assignments.handin_decision(item.view.assignment_id, item.attempt)
        return item.view.model_copy(update={"decision": decision})

    def replace_failed_photo(self, assignment_id: str, attempt: int) -> bool:
        with self._lock:
            for item in self.queue.items():
                if (
                    item.view.assignment_id == assignment_id and item.attempt == attempt
                    and item.view.method is HandinMethod.photo and item.view.status == "failed"
                    and self._waiting(item)
                ):
                    self.queue.discard(item.ref)
                    return True
        return False

    def retry(self, ref: str) -> HandinView | None:
        with self._lock:
            item = self.queue.get(ref)
            if item is None or not self._waiting(item):
                return None
            return self.queue.retry(ref)

    def cancel(self, assignment_id: str, now: datetime) -> None:
        with self._lock:
            self._assignments.cancel_handin(assignment_id, now)
            for item in self.queue.items():
                if item.view.assignment_id == assignment_id and item.view.verdict is None:
                    self.queue.discard(item.ref)

    def accept_wire(self, _topic: str, raw: bytes) -> None:
        self._results.put(raw)
        self.queue.wake()

    def on_result(self, message: HandinResultMessage, now: datetime) -> None:
        if message.thing_id != self._thing_id:
            return
        with self._lock:
            for item in self.queue.items():
                if (
                    message.assignment_id == item.view.assignment_id
                    and message.attempt == item.attempt
                    and message.verdict.handin_id == item.cloud_id
                    and message.verdict.method is item.view.method
                    and self._waiting(item)
                ):
                    self.queue.complete(item, message.verdict, now)
                    try:
                        self._assignments.handin_recorded(item.view.assignment_id, now)
                    except (AssignmentConflict, AssignmentNotFound):
                        _log.info("Assignment changed while recording hand-in %s", item.ref)
                    return
        _log.info("Ignored stale or unmatched hand-in result %s", message.event_id)

    def start(self, now: Callable[[], datetime]) -> None:
        if self._worker is None:
            self._worker = Thread(target=self._run, args=(now,), name="parentsense-uploads", daemon=True)
            self._worker.start()

    def _run(self, now: Callable[[], datetime]) -> None:
        # Sleep until work is queued, a result arrives, or the earliest retry is due, instead of polling the disk.
        while not self._stop.is_set():
            delay = 1.0
            try:
                self.queue.run_once(now(), self._live())
                while not self._results.empty():
                    try:
                        result = HandinResultMessage.model_validate_json(self._results.get_nowait())
                    except ValidationError:
                        _log.warning("Ignored an invalid hand-in result")
                        continue
                    self.on_result(result, now())
                delay = self.queue.next_due(now())
            except OSError:
                _log.warning("The upload queue could not be read or written")
            if not self._stop.is_set():
                self.queue.wait(delay)

    def close(self) -> None:
        self._stop.set()
        self.queue.wake()
        if self._worker is not None:
            self._worker.join()
        self.queue.close()
