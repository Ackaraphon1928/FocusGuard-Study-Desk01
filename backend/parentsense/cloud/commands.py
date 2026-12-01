"""Route short-lived guardian commands on the MQTT worker."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import datetime

from parentsense_contracts.cmd import AckStatus, Command, CommandAck, CommandKind
from parentsense_contracts.mqtt import device_topic
from pydantic import ValidationError

from ..._narrow import json_object
from .outbox import Outbox

CommandHandler = Callable[[Command, datetime], tuple[AckStatus, str | None]]

_log = logging.getLogger(__name__)


class CommandRouter:
    def __init__(self, outbox: Outbox, thing_id: str) -> None:
        self._outbox = outbox
        self._ack_topic = device_topic(thing_id, "cmd/ack")
        self._handlers: dict[CommandKind, CommandHandler] = {}
        self._recent: dict[str, tuple[datetime, CommandAck]] = {}

    def register(self, kind: CommandKind, handler: CommandHandler) -> None:
        self._handlers[kind] = handler

    def handle(self, raw: bytes, now: datetime) -> CommandAck | None:
        try:
            command, known = self._parse(raw)
        except ValueError:
            _log.warning("ignored a malformed ParentSense command")
            return None

        self._recent = {key: entry for key, entry in self._recent.items() if entry[0] >= now}
        already = self._recent.get(command.cmd_id)
        if already is not None:
            ack = already[1]
        else:
            handler = self._handlers.get(command.kind) if known else None
            status, check_id = AckStatus.rejected, None
            if command.expires_at <= now:
                status = AckStatus.expired
            elif handler is not None:
                try:
                    status, check_id = handler(command, now)
                except Exception:
                    _log.exception("ParentSense command handler failed")
            ack = CommandAck(cmd_id=command.cmd_id, status=status, at=now, check_id=check_id)
            if status is not AckStatus.expired:
                self._recent[command.cmd_id] = (command.expires_at, ack)
        self._outbox.enqueue_ack(self._ack_topic, ack)
        return ack

    @staticmethod
    def _parse(raw: bytes) -> tuple[Command, bool]:
        try:
            return Command.model_validate_json(raw), True
        except ValidationError as exc:
            errors = exc.errors(include_input=False)
            if len(errors) != 1 or errors[0]["loc"] != ("kind",) or errors[0]["type"] != "enum":
                raise
            payload = json_object(json.loads(raw))
            if payload is None or not isinstance(payload.get("kind"), str):
                raise
            # Reuse the contract's validation for the rest of an unrecognised command.
            payload["kind"] = "calibrate_posture" if payload.get("message") is None else "nudge"
            return Command.model_validate_json(json.dumps(payload)), False
