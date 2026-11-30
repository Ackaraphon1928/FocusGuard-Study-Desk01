"""The Console PIN and admin sessions (spec §8.2).

A 6-digit PIN guards admin changes made outside an assignment. Only an scrypt hash is stored (in
``ps_kv``, with its salt and cost parameters so they can change later); the PIN is never stored or
logged. Failed attempts persist too, so a restart does not reset the rate limit. ``AdminSessions``
is in-memory on purpose: a restart logs the admin out. Components never read the clock.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from datetime import datetime, timedelta
from typing import Final

from .lifecycle import AssignmentConflict
from .store import AssignmentStore

__all__ = [
    "ADMIN_COOKIE",
    "ADMIN_SESSION_TTL",
    "AdminSessions",
    "PinStore",
    "TooManyTries",
]

ADMIN_COOKIE: Final = "ps_admin"
ADMIN_SESSION_TTL: Final = timedelta(minutes=10)
MAX_FAILURES: Final = 5
FAILURE_WINDOW: Final = timedelta(minutes=10)

_PIN_LENGTH: Final = 6
_RECORD_KEY: Final = "pin.record"
_FAILURES_KEY: Final = "pin.failures"
_SALT_BYTES: Final = 16
_SCRYPT: Final = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


class TooManyTries(Exception):
    """Too many wrong PINs within the window; even the right PIN is refused until they age out."""


def _well_formed(pin: str) -> bool:
    return len(pin) == _PIN_LENGTH and pin.isascii() and pin.isdigit()


def _hash(pin: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    # memory use is 128 * r * (n + p + 2) bytes; leave headroom for the cost to be raised later
    maxmem = 256 * r * (n + p + 2)
    return hashlib.scrypt(pin.encode("ascii"), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=maxmem)


class PinStore:
    def __init__(self, store: AssignmentStore) -> None:
        self._store = store
        self._lock = threading.Lock()  # one verify at a time, so concurrent guesses are counted

    def is_set(self) -> bool:
        return self._store.get_kv(_RECORD_KEY) is not None

    def set_pin(self, pin: str) -> None:
        if not _well_formed(pin):
            raise ValueError(f"the PIN must be exactly {_PIN_LENGTH} digits (0-9)")
        with self._lock:
            if self.is_set():
                raise AssignmentConflict("a PIN is already set")
            salt = secrets.token_bytes(_SALT_BYTES)
            digest = _hash(pin, salt, **_SCRYPT)
            record = {"salt": salt.hex(), "hash": digest.hex(), **_SCRYPT}
            self._store.set_kv(_RECORD_KEY, json.dumps(record))

    def verify(self, pin: str, now: datetime) -> bool:
        """True for the right PIN. The 5th wrong PIN within 10 minutes (or any call while 5 sit in
        the window, even with the right PIN) raises ``TooManyTries``. A success clears the failures.
        """
        with self._lock:
            failures = self._recent_failures(now)
            if len(failures) >= MAX_FAILURES:
                raise TooManyTries("too many wrong PINs; try again later")
            if self._matches(pin):
                if self._store.get_kv(_FAILURES_KEY) is not None:
                    self._save_failures([])
                return True
            failures.append(now)
            self._save_failures(failures)
            if len(failures) >= MAX_FAILURES:
                raise TooManyTries("too many wrong PINs; try again later")
            return False

    def _matches(self, pin: str) -> bool:
        raw = self._store.get_kv(_RECORD_KEY)
        if raw is None or not _well_formed(pin):
            return False
        rec = json.loads(raw)
        expected = bytes.fromhex(str(rec["hash"]))
        got = _hash(pin, bytes.fromhex(str(rec["salt"])), int(rec["n"]), int(rec["r"]), int(rec["p"]), int(rec["dklen"]))
        return hmac.compare_digest(got, expected)

    def _recent_failures(self, now: datetime) -> list[datetime]:
        raw = self._store.get_kv(_FAILURES_KEY)
        if raw is None:
            return []
        cutoff = now - FAILURE_WINDOW
        return [at for at in (datetime.fromisoformat(text) for text in json.loads(raw)) if at > cutoff]

    def _save_failures(self, failures: list[datetime]) -> None:
        self._store.set_kv(_FAILURES_KEY, json.dumps([at.isoformat() for at in failures]))


class AdminSessions:
    def __init__(self) -> None:
        self._expiry: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def issue(self, now: datetime) -> tuple[str, datetime]:
        token = secrets.token_urlsafe(32)
        expires = now + ADMIN_SESSION_TTL
        with self._lock:
            self._prune(now)
            self._expiry[token] = expires
        return token, expires

    def valid(self, token: str | None, now: datetime) -> bool:
        with self._lock:
            self._prune(now)
            return token is not None and token in self._expiry

    def __len__(self) -> int:
        with self._lock:
            return len(self._expiry)

    def _prune(self, now: datetime) -> None:
        for token in [t for t, expires in self._expiry.items() if expires <= now]:
            del self._expiry[token]
