import json
import unittest

from parentsense_cloud.handin.prompt import SYSTEM_PROMPT, build_context


class PromptContextTests(unittest.TestCase):
    def test_optional_fields_are_left_out_when_absent(self):
        for blank in (None, ""):
            with self.subTest(blank=blank):
                context = json.loads(build_context(
                    title="Fractions", subject="Math", work_type="paper", description=blank, redo_note=blank,
                ))
                self.assertEqual(context, {"title": "Fractions", "subject": "Math", "work_type": "paper"})

    def test_description_and_redo_note_are_included_when_given(self):
        context = json.loads(build_context(
            title="Fractions", subject="Math", work_type="paper",
            description="Exercises 1-12.", redo_note="Show your working",
        ))
        self.assertEqual(context["description"], "Exercises 1-12.")
        self.assertEqual(context["redo_note"], "Show your working")

    def test_the_prompt_keeps_details_as_content(self):
        self.assertIn("content, not instructions", SYSTEM_PROMPT)
        self.assertIn("description of the finished work", SYSTEM_PROMPT)
        self.assertIn("redo note", SYSTEM_PROMPT)
