"""Fetch each assignment's description ("what the finished work should look like") from the cloud.

The description is too big for the ``assignments`` Shadow (7 KB for 20 items), so the desk reads it from
``GET /v1/devices/{thingId}/assignments/{id}/brief`` and keeps it in SQLite ``ps_kv`` as
``assignment_brief:<id>``. Fetching runs on its own thread: the runtime tick and the Shadow handler only
call :meth:`BriefSync.request`, which never blocks and never raises. A failed fetch retries with backoff,
so a desk that is offline catches up when it reconnects.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from threading import Event, Lock, Thread
from typing import Protocol

import httpx

from ..._narrow import json_object
from .device_client import AuthenticatedClient
from .device_client.api.default import get_assignment_brief
from .device_client.errors import UnexpectedStatus
from .device_client.models import AssignmentBrief

__all__ = ["BriefSync", "BriefStore", "brief_key"]

_log = logging.getLogger(__name__)
_ERRORS = (httpx.HTTPError, httpx.InvalidURL, OSError, UnexpectedStatus, ValueError, KeyError)
_FIRST_RETRY = 5.0
_MAX_RETRY = 300.0
_IDLE = 300.0
# A 404 means the cloud does not know this assignment (yet). The next Shadow version asks again.
_NOT_FOUND_TRIES = 3


class BriefStore(Protocol):
    """The slice of the assignment store this module uses."""

    def get_kv(self, key: str) -> str | None: ...

    def set_kv(self, key: str, value: str) -> None: ...


def brief_key(assignment_id: str) -> str:
    return f"assignment_brief:{assignment_id}"


@dataclass
class _Pending:
    generation: int
    next_try: float = 0.0
    tries: int = 0


class BriefSync:
    def __init__(
        self, store: BriefStore, client: AuthenticatedClient | None, thing_id: str,
        *, monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._client = client
        self._thing_id = thing_id
        self._monotonic = monotonic
        self._lock = Lock()
        self._pending: dict[str, _Pending] = {}
        self._generation = 0
        self._wake = Event()
        self._stop = Event()
        self._worker: Thread | None = None

    # -- reading ----------------------------------------------------------------------------

    def fetched(self, assignment_id: str) -> bool:
        return self._store.get_kv(brief_key(assignment_id)) is not None

    def description(self, assignment_id: str) -> str | None:
        """The cached description, or ``None`` until it is fetched or when there is none."""
        raw = self._store.get_kv(brief_key(assignment_id))
        if raw is None:
            return None
        try:
            value = json_object(json.loads(raw))
        except ValueError:
            return None
        text = value.get("description") if value is not None else None
        return text if isinstance(text, str) and text else None

    # -- asking -----------------------------------------------------------------------------

    def request(self, assignment_id: str) -> None:
        """Fetch this assignment's brief soon. Safe from any thread; replaces a retry in progress."""
        if self._client is None:
            return
        with self._lock:
            self._generation += 1
            self._pending[assignment_id] = _Pending(self._generation)
        self._wake.set()

    def request_missing(self, assignment_ids: Iterable[str]) -> None:
        """After a restart: ask for every given assignment whose brief was never fetched."""
        for assignment_id in assignment_ids:
            if not self.fetched(assignment_id):
                self.request(assignment_id)

    # -- the worker -------------------------------------------------------------------------

    def run_once(self) -> float:
        """Fetch what is due. Returns how long to wait before the next attempt."""
        with self._lock:
            due = [
                (assignment_id, entry.generation) for assignment_id, entry in self._pending.items()
                if entry.next_try <= self._monotonic()
            ]
        for assignment_id, generation in due:
            if self._stop.is_set():
                break
            self._fetch(assignment_id, generation)
        with self._lock:
            if not self._pending:
                return _IDLE
            return max(0.1, min(entry.next_try for entry in self._pending.values()) - self._monotonic())

    def _fetch(self, assignment_id: str, generation: int) -> None:
        client = self._client
        if client is None:
            return
        try:
            response = get_assignment_brief.sync_detailed(self._thing_id, assignment_id, client=client)
            brief = response.parsed
            if isinstance(brief, AssignmentBrief) and brief.assignment_id == assignment_id:
                text = brief.description if isinstance(brief.description, str) else None
                self._store.set_kv(brief_key(assignment_id), json.dumps({"description": text}))
                self._finish(assignment_id, generation)
                return
            if response.status_code == 404:
                self._retry(assignment_id, generation, give_up_after=_NOT_FOUND_TRIES)
                return
            raise ValueError("The cloud sent no assignment brief")
        except _ERRORS as exc:
            _log.info("assignment brief for %s is not available yet (%s)", assignment_id, type(exc).__name__)
        except Exception:  # never let one bad response end the worker
            _log.exception("assignment brief fetch failed unexpectedly")
        self._retry(assignment_id, generation)

    def _finish(self, assignment_id: str, generation: int) -> None:
        with self._lock:
            entry = self._pending.get(assignment_id)
            # A newer request (a guardian edit) arrived while this one was in flight: keep it.
            if entry is not None and entry.generation == generation:
                del self._pending[assignment_id]

    def _retry(self, assignment_id: str, generation: int, *, give_up_after: int | None = None) -> None:
        with self._lock:
            entry = self._pending.get(assignment_id)
            if entry is None or entry.generation != generation:
                return
            entry.tries += 1
            if give_up_after is not None and entry.tries >= give_up_after:
                del self._pending[assignment_id]
                return
            entry.next_try = self._monotonic() + min(_MAX_RETRY, _FIRST_RETRY * 2 ** (entry.tries - 1))

    def start(self, assignment_ids: Iterable[str] = ()) -> None:
        if self._worker is not None or self._client is None:
            return
        self.request_missing(assignment_ids)
        self._worker = Thread(target=self._run, name="parentsense-briefs", daemon=True)
        self._worker.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            delay = self.run_once()
            if self._stop.is_set():
                return
            self._wake.wait(delay)
            self._wake.clear()

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._worker is not None:
            self._worker.join(timeout=15)
