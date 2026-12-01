"""Guardian commands use real activity scheduling and respect assignment state."""
from datetime import timedelta
from unittest.mock import patch

from backend.parentsense.cloud.handlers import capture_now_handler, nudge_handler
from parentsense_contracts.cmd import AckStatus, Command, CommandKind
from tests.test_ps_activity import CheckApiTests


class GuardianCommandTests(CheckApiTests):
    def command(self, kind, message=None):
        at = self.ps.now()
        return Command(cmd_id='guardian-1', kind=kind, issued_at=at,
                       expires_at=at + timedelta(seconds=30), message=message)

    def test_nudge_requires_active_and_exposes_message(self):
        emitted = []
        def emit(message, at):
            emitted.append((message, at))
            self.ps._guardian_nudge(message, at)
        handler = nudge_handler(self.ps.manager, emit)
        cmd = self.command(CommandKind.nudge, 'Keep going!')
        self.assertEqual(handler(cmd, self.ps.now())[0], AckStatus.not_in_assignment)
        self.assertEqual(emitted, [])
        self.start()
        self.assertEqual(handler(cmd, self.ps.now())[0], AckStatus.done)
        self.assertEqual(self.client.get('/api/nudges/latest').json()['message'], 'Keep going!')

    def test_peek_opens_a_real_check_and_reuses_open_check(self):
        self.start()
        self.tick(3, desk=True)
        handle = capture_now_handler(self.ps.manager, self.ps.activity, self.ps._state)
        cmd = self.command(CommandKind.capture_now)
        status, check_id = handle(cmd, self.ps.now())
        self.assertEqual(status, AckStatus.done)
        self.assertTrue(self.sent.wait(5))
        def unavailable_state():
            raise AssertionError("a busy check should not read the camera gate")
        busy_handler = capture_now_handler(self.ps.manager, self.ps.activity, unavailable_state)
        self.assertEqual(busy_handler(cmd, self.ps.now()), (AckStatus.done, check_id))
        current = self.client.get('/api/checks/current').json()
        self.assertTrue(current['by_guardian'])
        self.assertEqual(current['check_id'], check_id)
        self.settle()
