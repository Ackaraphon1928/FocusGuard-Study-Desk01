from datetime import UTC, datetime
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from parentsense_cloud.common.config import CloudConfig
from parentsense_cloud.report.narrative import NarrativeContext, build_narrative, render
from parentsense_contracts.family import ReportPersona
from test_report_numbers import ReportNumbersTests
from parentsense_cloud.report.numbers import report_numbers


class NarrativeTests(unittest.TestCase):
    def setUp(self):
        sample = ReportNumbersTests()
        sample.setUp()
        self.numbers = report_numbers(sample.window, [], None, sample.assignment)
        self.config = CloudConfig(stage='test', table_names={}, media_bucket='', influx_url='',
                                  influx_token_parameter='', iot_data_endpoint='', gemini_project='p', gemini_credentials='c')
        self.ctx = NarrativeContext(title='Math', subject='Math', persona=ReportPersona.supportive,
                                    household_id='h1', assignment_id='a1', cousin_name=None, material=None)
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def build(self, ctx=None):
        return build_narrative(self.numbers, ctx or self.ctx, self.config, now=self.now)

    def test_model_renders_only_named_facts(self):
        with patch('parentsense_cloud.report.narrative.generate', return_value=SimpleNamespace(text='{on_task_min} minutes on task. Good.')) as call:
            result = self.build()
        self.assertEqual((result.text, result.source, result.cousin_line), ('34 minutes on task. Good.', 'model', None))
        self.assertEqual(call.call_args.kwargs['images'], [])

    def test_rejects_digits_unknown_fields_and_format_tricks(self):
        for value in ('34 minutes on task', 'You studied for two hours', 'Twenty-one minutes on task',
                      'You finished twice', 'You studied for an hour', 'You studied ½ hour',
                      '{invented} minutes', '{on_task_min.__class__}', '{on_task_min!r}', 'x' * 601):
            with self.subTest(value=value), patch('parentsense_cloud.report.narrative.generate', return_value=SimpleNamespace(text=value)):
                result = self.build()
                self.assertEqual(result.source, 'template')
        self.assertIsNone(render('{temperature_c_avg}', {'on_task_min': '34'}))

    def test_model_failure_has_template_and_real_numbers(self):
        with patch('parentsense_cloud.report.narrative.generate', side_effect=RuntimeError('down')):
            result = self.build()
        self.assertEqual(result.source, 'template')
        self.assertIn('34', result.text)
        self.assertEqual(result.generated_at, self.now)

    def test_asian_parent_finished_early_has_footnote(self):
        from dataclasses import replace
        numbers = replace(self.numbers, elapsed_min=22, finished_early=True)
        ctx = NarrativeContext(title='Study', subject='Math', persona=ReportPersona.asian_parent,
                               household_id='h1', assignment_id='a1', cousin_name='Cousin Bank', material=None)
        with patch('parentsense_cloud.report.narrative.generate', return_value=None):
            result = build_narrative(numbers, ctx, self.config, now=self.now)
        self.assertIn('Early is not finished.', result.text)
        self.assertTrue(result.cousin_line.startswith('Cousin Bank did'))
        self.assertEqual(result.footnote, 'Cousin is fictional. Comparison for fun.')
