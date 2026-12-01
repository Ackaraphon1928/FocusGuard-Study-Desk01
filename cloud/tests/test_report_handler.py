from unittest.mock import patch

from base import CloudTestCase
from test_report_numbers import ReportNumbersTests
from parentsense_cloud.common.ddb import AssignmentRow, HandinRow, WindowRow, attempt_key
from parentsense_contracts.handin import HandinVerdict, Completion
from parentsense_cloud.report.narrative import build_narrative
from parentsense_cloud.report.handler import handler


class ReportHandlerTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.seed_paired_desk()
        sample = ReportNumbersTests()
        sample.setUp()
        self.assignment = AssignmentRow.model_validate({**sample.assignment.model_dump(), 'thing_id': self.thing,
                                                        'redo_count': 1}, strict=False)
        self.tables.assignments.put(self.assignment, self.thing, 'a1')
        for attempt in (1, 2):
            row = WindowRow.model_validate({**sample.window.model_dump(), 'attempt': attempt}, strict=False)
            self.tables.windows.put(row, 'a1', attempt_key(attempt))
        self.enterContext(patch('parentsense_cloud.report.handler.get_tables', return_value=self.tables))
        self.enterContext(patch('parentsense_cloud.report.narrative.generate', return_value=None))

    def test_attempts_are_stored_separately(self):
        handler({'assignment_id': 'a1', 'attempt': 1}, None)
        first = self.tables.reports.get('a1', '1')
        self.assertIsNotNone(first)
        handler({'assignment_id': 'a1', 'attempt': 2}, None)
        self.assertEqual(self.tables.reports.get('a1', '1'), first)
        second = self.tables.reports.get('a1', '2')
        self.assertIsNotNone(second)
        self.assertEqual(second.source, 'template')
        self.assertIn('34', second.text)

    def test_late_handin_is_used_only_for_its_current_attempt(self):
        verdict = HandinVerdict.model_validate({'handin_id': 'h2', 'method': 'mark_done',
            'matches_subject': None, 'material': None, 'completion': 'SELF_REPORTED',
            'confidence': None, 'evidence': None, 'reuse_suspected': False, 'late': False}, strict=False)
        self.tables.handins.put(HandinRow(assignment_id='a1', verdict=verdict), 'h2')
        self.tables.assignments.put(self.assignment.model_copy(update={'handin_id': 'h2'}), self.thing, 'a1')
        with patch('parentsense_cloud.report.handler.build_narrative', wraps=build_narrative) as build:
            handler({'assignment_id': 'a1', 'attempt': 1}, None)
            self.assertIsNone(build.call_args.args[0].completion)
            handler({'assignment_id': 'a1', 'attempt': 2}, None)
            self.assertEqual(build.call_args.args[0].completion, Completion.SELF_REPORTED)

    def test_earlier_attempt_handin_survives_redo_and_missing_window_id(self):
        verdict = HandinVerdict.model_validate({'handin_id': 'h1', 'method': 'mark_done',
            'matches_subject': None, 'material': None, 'completion': 'SELF_REPORTED',
            'confidence': None, 'evidence': None, 'reuse_suspected': False, 'late': False}, strict=False)
        self.tables.handins.put(HandinRow(assignment_id='a1', verdict=verdict), 'h1')
        self.tables.handins.table.put_item(Item={'pk': 'attempt#a1#1', 'handin_id': 'h1',
                                                 'submitted_at': '2026-01-01T00:00:00+00:00'})
        with patch('parentsense_cloud.report.handler.build_narrative', wraps=build_narrative) as build:
            handler({'assignment_id': 'a1', 'attempt': 1}, None)
            self.assertEqual(build.call_args.args[0].completion, Completion.SELF_REPORTED)
            handler({'assignment_id': 'a1', 'attempt': 2}, None)
            self.assertIsNone(build.call_args.args[0].completion)

    def test_missing_or_invalid_window_never_writes_a_report(self):
        with self.assertRaises(LookupError):
            handler({'assignment_id': 'a1', 'attempt': 3}, None)
        self.assertIsNone(self.tables.reports.get('a1', '3'))
        for event in ({'assignment_id': 'a1', 'attempt': True}, {'assignment_id': 'a1', 'attempt': -1}, {}):
            with self.subTest(event=event), self.assertRaises(ValueError):
                handler(event, None)
