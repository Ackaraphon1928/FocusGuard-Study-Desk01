import json
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from parentsense_contracts.cmd import AckStatus, Command, CommandAck, CommandKind

from backend.parentsense.cloud.commands import CommandRouter
from backend.parentsense.cloud.outbox import Outbox

from tests.test_ps_outbox import NOW


class CommandTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.outbox = Outbox(Path(directory.name) / "cmd.sqlite")
        self.addCleanup(self.outbox.close)
        self.router = CommandRouter(self.outbox, "desk001")
        self.valid = Command(
            cmd_id="cmd1", kind=CommandKind.capture_now, issued_at=NOW,
            expires_at=NOW + timedelta(seconds=30), message=None,
        )

    def assert_outbox_ack(self, expected: CommandAck):
        row, = self.outbox.peek(5)
        self.assertEqual(row.topic, "parentsense/v1/desk001/cmd/ack")
        self.assertEqual(row.qos, 1)
        self.assertEqual(CommandAck.model_validate_json(row.payload_json), expected)

    def test_expired_command_does_not_reach_handler(self):
        handler = Mock()
        self.router.register(CommandKind.capture_now, handler)
        ack = self.router.handle(self.valid.model_dump_json().encode(), NOW + timedelta(seconds=31))
        self.assertEqual(ack.status, AckStatus.expired)
        handler.assert_not_called()
        self.assert_outbox_ack(ack)

    def test_unregistered_and_unknown_commands_are_rejected(self):
        for kind in ("calibrate_posture", "future_command"):
            with self.subTest(kind=kind):
                raw = json.dumps(dict(self.valid.model_dump(mode="json"), kind=kind, cmd_id=kind)).encode()
                ack = self.router.handle(raw, NOW)
                self.assertEqual(ack.status, AckStatus.rejected)
                self.assert_outbox_ack(ack)
                self.outbox.ack([self.outbox.peek(1)[0].id])

    def test_registered_handler_status_and_check_id(self):
        handler = Mock(return_value=(AckStatus.not_in_assignment, "check1"))
        self.router.register(CommandKind.capture_now, handler)
        ack = self.router.handle(self.valid.model_dump_json().encode(), NOW)
        self.assertEqual((ack.status, ack.check_id), (AckStatus.not_in_assignment, "check1"))
        handler.assert_called_once_with(self.valid, NOW)
        self.assert_outbox_ack(ack)

    def test_malformed_command_is_logged_and_has_no_ack(self):
        with self.assertLogs("backend.parentsense.cloud.commands", level="WARNING"):
            self.assertIsNone(self.router.handle(b"{", NOW))
        self.assertEqual(self.outbox.depth(), 0)

    def test_command_redelivery_replays_ack_without_repeating_handler(self):
        handler = Mock(return_value=(AckStatus.done, None))
        self.router.register(CommandKind.capture_now, handler)
        payload = self.valid.model_dump_json().encode()
        first = self.router.handle(payload, NOW)
        second = self.router.handle(payload, NOW + timedelta(seconds=1))
        self.assertEqual(first, second)
        handler.assert_called_once()
        self.assertEqual(self.outbox.depth(), 2)
