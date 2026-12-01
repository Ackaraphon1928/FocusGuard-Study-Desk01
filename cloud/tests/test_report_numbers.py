from datetime import UTC, datetime, timedelta
import unittest

from parentsense_cloud.report.cousin import cousin_line
from parentsense_cloud.report.numbers import placeholders, report_numbers
from parentsense_cloud.portal.views import TimelineItem
from parentsense_contracts.assignment import Assignment
from parentsense_contracts.ledger import WindowSummary


class ReportNumbersTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 1, tzinfo=UTC)
        self.assignment = Assignment.model_validate({
            'assignment_id': 'a1', 'household_id': 'h1', 'thing_id': 'desk', 'student_id': 's',
            'created_by': 'g', 'kind': 'study_block', 'title': 'Study', 'subject': 'Math',
            'work_type': 'paper', 'start_after': self.start, 'due_by': self.start + timedelta(hours=1),
            'expected_minutes': 30, 'handin_methods': [], 'handin_default': None, 'allow_late': False,
            'state': 'FINISHED',
        }, strict=False)
        self.window = WindowSummary.model_validate({
            'assignment_id': 'a1', 'attempt': 1, 'started_at': self.start,
            'ended_at': self.start + timedelta(minutes=34), 'end_state': 'FINISHED',
            'totals': {'seconds': {'on_task': 2040, 'screen': 0, 'off_task': 0, 'break': 0,
                                   'unverified': 0, 'paused': 0, 'offline': 0}, 'unverified_by_reason': {}},
            'phone_parked_seconds': 180, 'handin_id': None, 'clock_unsynced': False, 'lock_violations': 0,
            'conditions': {'temperature_c_avg': None, 'humidity_percent_avg': None, 'noise_dbfs_avg': -36.2,
                           'posture_good_ratio': .61, 'motion_episodes': None, 'posture_warnings': 0},
        }, strict=False)

    def test_minutes_and_unavailable_values(self):
        result = report_numbers(self.window, [], None, self.assignment)
        self.assertEqual((result.on_task_min, result.phone_parked_min, result.elapsed_min), (34, 3, 34))
        self.assertEqual(result.posture_good_pct, 61)
        values = placeholders(result)
        self.assertNotIn('temperature_c_avg', values)
        self.assertEqual(values['on_task_min'], '34')
        self.assertIsNone(result.completion)

    def test_finished_early_uses_recorded_time(self):
        seconds = dict(self.window.totals.seconds)
        seconds[next(key for key in seconds if key.value == 'on_task')] = 22 * 60
        totals = self.window.totals.model_copy(update={'seconds': seconds})
        result = report_numbers(self.window.model_copy(update={'totals': totals}), [], None, self.assignment)
        self.assertTrue(result.finished_early)
        self.assertFalse(report_numbers(self.window, [], None, self.assignment).finished_early)

    def test_paused_and_offline_time_does_not_hide_an_early_finish(self):
        from parentsense_contracts.ledger import LedgerCategory
        seconds = dict(self.window.totals.seconds)
        seconds[LedgerCategory.on_task] = 22 * 60
        seconds[LedgerCategory.paused] = 5 * 60
        seconds[LedgerCategory.offline] = 5 * 60
        window = self.window.model_copy(update={'totals': self.window.totals.model_copy(update={'seconds': seconds})})
        result = report_numbers(window, [], None, self.assignment)
        self.assertEqual(result.elapsed_min, 22)
        self.assertTrue(result.finished_early)

    def test_cousin_is_stable_and_in_range_after_rounding(self):
        result = report_numbers(self.window, [], None, self.assignment)
        for i in range(200):
            line, footnote = cousin_line(result, household_id='h1', assignment_id=str(i), cousin_name='Cousin Bank')
            self.assertEqual(line, cousin_line(result, household_id='h1', assignment_id=str(i), cousin_name='Cousin Bank')[0])
            amount = int(line.split(' did ')[1].split(' min')[0])
            self.assertEqual(amount % 5, 0)
            self.assertGreaterEqual(amount, result.on_task_min * 1.10 - 2.5)
            self.assertLessEqual(amount, result.on_task_min * 1.35 + 2.5)
            self.assertEqual(footnote, 'Cousin is fictional. Comparison for fun.')
        self.assertTrue(cousin_line(result, household_id='h1', assignment_id='a1', cousin_name=None)[0].startswith('Your cousin did'))

    def test_confirmation_does_not_count_as_a_second_episode(self):
        def verdict(i, label, trigger):
            return TimelineItem.model_validate({'ts': self.start + timedelta(seconds=i), 'kind': 'verdict', 'text': label,
                'verdict': {'check_id': str(i), 'label': label, 'confidence': .9, 'tier': 3,
                            'trigger': trigger, 'captured_at': self.start + timedelta(seconds=i)}}, strict=False)
        timeline = [verdict(1, 'PHONE_IN_USE', 'T1'), verdict(30, 'PHONE_IN_USE', 'T6'),
                    verdict(60, 'READING', 'T4'), verdict(90, 'HEAD_DOWN', 'T1')]
        result = report_numbers(self.window, timeline, None, self.assignment)
        self.assertEqual((result.off_task_episodes, result.phone_episodes, result.head_down_episodes), (2, 1, 1))
