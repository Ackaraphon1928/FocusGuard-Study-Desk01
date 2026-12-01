from datetime import timedelta
from unittest.mock import patch

from base import CloudTestCase
from test_report_numbers import ReportNumbersTests
from parentsense_cloud.common.ddb import AssignmentRow
from parentsense_contracts.cmd import Command
from parentsense_contracts.assignment import AssignmentState


class CommandTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        sample = ReportNumbersTests()
        sample.setUp()
        self.row = AssignmentRow.model_validate({**sample.assignment.model_dump(), 'thing_id': self.thing,
                                                 'state': 'ACTIVE'}, strict=False)
        self.tables.assignments.put(self.row, self.thing, 'a1')
        self.publisher = self.enterContext(patch('parentsense_cloud.portal.routes_cmd.iot_data')).return_value
        self.path = f'/v1/devices/{self.thing}/cmd'

    def test_requires_active_and_valid_message(self):
        self.tables.assignments.put(self.row.model_copy(update={'state': AssignmentState.SCHEDULED}), self.thing, 'a1')
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'}).status_code, 409)
        self.tables.assignments.put(self.row, self.thing, 'a1')
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge'}).status_code, 422)
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'x' * 81}).status_code, 422)

    def test_limits_ttl_offline_and_authorization(self):
        for _ in range(3):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'}).status_code, 429)
        for _ in range(6):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'}).status_code, 429)
        command = Command.model_validate_json(self.publisher.publish.call_args.kwargs['payload'])
        self.assertEqual(command.expires_at - command.issued_at, timedelta(seconds=30))
        with patch('parentsense_cloud.portal.routes_cmd.now', return_value=command.expires_at + timedelta(seconds=1)):
            self.assertEqual(self.portal.get('/v1/cmd/' + command.cmd_id, headers=self.guardian).json()['status'], 'device_offline')
        self.assertEqual(self.portal.get('/v1/cmd/' + command.cmd_id, headers={'X-Test-User': 'other'}).status_code, 404)

    def test_failed_publishes_and_database_writes_release_reservations(self):
        self.publisher.publish.side_effect = RuntimeError('publish failed')
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'})
        self.publisher.publish.side_effect = None
        with patch.object(self.tables.commands, 'put', side_effect=RuntimeError('write failed')):
            with self.assertRaises(RuntimeError):
                self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'})
        for _ in range(3):
            self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'}).status_code, 200)
        self.assertEqual(self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Hello'}).status_code, 429)

    def test_release_only_removes_its_own_reservation(self):
        from datetime import UTC, datetime
        from parentsense_cloud.portal.routes_cmd import _release, _reserve
        from parentsense_contracts.cmd import CommandKind
        at = datetime.now(UTC)
        key = {'pk': f'rate#nudge#{self.thing}'}
        self.tables.commands.table.put_item(Item={**key, 'times': [int(at.timestamp() * 1000)], 'revision': 1})
        _reserve(self.tables, self.thing, CommandKind.nudge, at, 'first')
        _reserve(self.tables, self.thing, CommandKind.nudge, at, 'second')
        _release(self.tables, self.thing, CommandKind.nudge, 'first')
        times = self.tables.commands.table.get_item(Key=key)['Item']['times']
        self.assertEqual(len(times), 2)
        self.assertEqual(times[1]['token'], 'second')

    def test_command_does_not_follow_device_to_another_household(self):
        from parentsense_cloud.common.ddb import MembershipRow
        from parentsense_cloud.portal.views import Household
        response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
        cmd_id = response.json()['cmd_id']
        self.tables.households.put(Household(household_id='h2', name='Other', timezone='UTC'), 'h2')
        self.tables.memberships.put(MembershipRow(), 'other', 'h2')
        self.tables.devices.put(self.device.model_copy(update={'household_id': 'h2'}), self.thing)
        self.assertEqual(self.portal.get('/v1/cmd/' + cmd_id, headers={'X-Test-User': 'other'}).status_code, 404)

    def test_late_ack_cannot_reverse_offline(self):
        from datetime import UTC, datetime
        from parentsense_cloud.ingest.handler import _apply_ack
        from parentsense_contracts.cmd import AckStatus, CommandAck
        response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
        cmd_id = response.json()['cmd_id']
        table = self.tables.commands.table
        table.update_item(Key={'pk': cmd_id}, UpdateExpression='SET deadline_at = :deadline',
                          ExpressionAttributeValues={':deadline': '2000-01-01T00:00:00.000000+00:00'})
        _apply_ack(self.tables, self.thing, CommandAck(cmd_id=cmd_id, status=AckStatus.done,
                                                       at=datetime.now(UTC), check_id='c1'))
        self.assertEqual(self.tables.commands.get(cmd_id).status, 'sent')

    def test_presets(self):
        response = self.portal.get('/v1/nudge-presets?persona=asian_parent', headers=self.guardian)
        self.assertIn('Phone. Now. In the parking spot.', response.json())

    def test_asian_parent_mode_allows_unlimited_peek_but_keeps_nudge_limit(self):
        settings = self.portal.patch(f'/v1/devices/{self.thing}/settings', headers=self.guardian,
                                     json={'report_persona': 'asian_parent'})
        self.assertEqual(settings.status_code, 200, settings.text)

        for _ in range(10):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
            self.assertEqual(response.status_code, 200)
        self.assertIsNone(
            self.tables.commands.table.get_item(Key={'pk': f'rate#capture_now#{self.thing}'}).get('Item')
        )

        for _ in range(3):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Focus'})
            self.assertEqual(response.status_code, 200)
        nudge_capped = self.portal.post(self.path, headers=self.guardian, json={'kind': 'nudge', 'message': 'Focus'})
        self.assertEqual(nudge_capped.status_code, 429)
        self.assertEqual(nudge_capped.json()['detail'], 'Nudge limit reached (3 per hour).')

        switched = self.portal.patch(f'/v1/devices/{self.thing}/settings', headers=self.guardian,
                                     json={'report_persona': 'supportive'})
        self.assertEqual(switched.status_code, 200, switched.text)

        for _ in range(6):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
            self.assertEqual(response.status_code, 200)
        peek_capped = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
        self.assertEqual(peek_capped.status_code, 429)
        self.assertEqual(peek_capped.json()['detail'], 'Peek limit reached (6 per hour).')

    def test_peek_rate_limited_when_device_family_is_none(self):
        self.tables.devices.put(self.device.model_copy(update={'family': None}), self.thing)
        for _ in range(6):
            response = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
            self.assertEqual(response.status_code, 200)
        capped = self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
        self.assertEqual(capped.status_code, 429)
        self.assertEqual(capped.json()['detail'], 'Peek limit reached (6 per hour).')

    def test_asian_parent_peek_publish_failure_propagates_without_release(self):
        settings = self.portal.patch(f'/v1/devices/{self.thing}/settings', headers=self.guardian,
                                     json={'report_persona': 'asian_parent'})
        self.assertEqual(settings.status_code, 200, settings.text)
        self.publisher.publish.side_effect = RuntimeError('publish failed')
        with patch('parentsense_cloud.portal.routes_cmd._release') as release_mock:
            with self.assertRaises(RuntimeError):
                self.portal.post(self.path, headers=self.guardian, json={'kind': 'capture_now'})
            release_mock.assert_not_called()
