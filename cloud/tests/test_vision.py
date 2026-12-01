import base64
import json
import os
from datetime import date
from unittest.mock import Mock, patch

import requests
from base import CloudTestCase
from parentsense_cloud.common.gemini import MODEL
from parentsense_cloud.device.views import VisionCheckResponse
from parentsense_cloud.vision.budget import reserve
from parentsense_cloud.vision.handler import handler
from parentsense_contracts.family import AgeProfile, default_rules

JPEG = b"\xff\xd8\xff\xe0 a desk crop, never a real picture \xff\xd9"
IMAGE = base64.b64encode(JPEG).decode("ascii")
assert IMAGE.startswith("/9j/")
CONTEXT = {"posture": "LEAN_FORWARD", "occupied": 1, "accel_dyn_g": 0.04, "noise_dbfs": -34.2, "temperature_c": 29.8}


class VisionTests(CloudTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, {
            "GEMINI_PROJECT_ID": "test-project", "GEMINI_AWS_CREDENTIALS": "{}", "VISION_DAILY_BUDGET": "150",
        }))
        self.seed_paired_desk()
        self.session = Mock()
        self.enterContext(patch("parentsense_cloud.common.gemini._session", return_value=self.session))
        self.today = date(2026, 12, 1)
        self.enterContext(patch("parentsense_cloud.vision.handler.utc_today", side_effect=lambda: self.today))

    def answer(self, result: str | dict[str, object] | None = None):
        if result is None:
            result = {
                "activity": "WRITING", "confidence": 0.86, "material": "math worksheet",
                "evidence": "Pencil on a printed worksheet; both hands on the desk.",
            }
        text = result if isinstance(result, str) else json.dumps(result)
        self.session.request.return_value.json.return_value = {"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": text}]},
        }]}

    def post(self, *, thing: str | None = None, image: str = IMAGE, body: dict[str, object] | None = None, **extra: object):
        payload = body if body is not None else {
            "image_jpeg_b64": image, "check_id": "c-901", "trigger": "T4", "assignment_id": "a1", "context": CONTEXT,
        }
        event = {"pathParameters": {"thingId": thing or self.thing}, "body": json.dumps(payload), **extra}
        reply = handler(event, None)
        return reply["statusCode"], json.loads(reply["body"])

    def row(self):
        return self.tables.devices.table.get_item(Key={"pk": self.thing}, ConsistentRead=True)["Item"]

    def set_family(self, **changes: object):
        family = default_rules(AgeProfile.lower_secondary).model_copy(update=changes)
        self.tables.devices.table.update_item(
            Key={"pk": self.thing}, UpdateExpression="SET #family = :f", ExpressionAttributeNames={"#family": "family"},
            ExpressionAttributeValues={":f": json.loads(family.model_dump_json())},
        )

    def test_valid_structured_result(self):
        self.answer()
        status, body = self.post()
        self.assertEqual(status, 200)
        self.assertEqual(
            (body["activity"], body["confidence"], body["material"], body["model"]),
            ("WRITING", 0.86, "math worksheet", MODEL),
        )
        self.assertIsInstance(body["latency_ms"], int)
        VisionCheckResponse.model_validate(body)
        sent = self.session.request.call_args.kwargs["json"]
        self.assertEqual(sent["generationConfig"]["temperature"], 0)
        schema = sent["generationConfig"]["responseJsonSchema"]
        self.assertEqual(
            schema["properties"]["activity"]["enum"],
            ["WRITING", "READING", "SCREEN_WORK", "PHONE_IN_USE", "HEAD_DOWN", "OTHER", "UNCLEAR"],
        )
        content = sent["contents"][0]["parts"]
        self.assertEqual(content[1]["inlineData"], {"mimeType": "image/jpeg", "data": IMAGE})
        self.assertIn("posture LEAN_FORWARD", content[0]["text"])

    def test_the_prompt_never_asks_to_identify(self):
        from parentsense_cloud.vision.prompt import SYSTEM_PROMPT

        self.assertIn("Never identify", SYSTEM_PROMPT)
        self.assertIn("UNCLEAR", SYSTEM_PROMPT)

    def test_the_prompt_describes_the_whole_frame_and_uses_the_head(self):
        from parentsense_cloud.vision.prompt import SYSTEM_PROMPT

        self.assertNotIn("below the shoulders", SYSTEM_PROMPT)
        self.assertIn("head, upper body, hands", SYSTEM_PROMPT)
        self.assertIn("direction of the head", SYSTEM_PROMPT)
        self.assertIn("never identify, name or describe who", SYSTEM_PROMPT.lower().replace("\n", " "))

    def test_prose_answer_is_unclear(self):
        self.answer("It looks like the student is writing.")
        status, body = self.post()
        self.assertEqual((status, body["activity"], body["confidence"]), (200, "UNCLEAR", 0))

    def test_label_outside_enum_is_unclear(self):
        self.answer({"activity": "SLEEPING", "confidence": 0.9})
        status, body = self.post()
        self.assertEqual((status, body["activity"], body["confidence"]), (200, "UNCLEAR", 0))

    def test_invalid_structured_result_is_unclear(self):
        for bad in ({"confidence": 0.9}, {"activity": "WRITING"}, {"activity": "WRITING", "confidence": 1.5},
                    {"activity": "WRITING", "confidence": "high"}):
            with self.subTest(bad=bad):
                self.answer(bad)
                status, body = self.post()
                self.assertEqual((status, body["activity"]), (200, "UNCLEAR"))

    def test_long_text_is_clipped_not_rejected(self):
        self.answer({"activity": "READING", "confidence": 0.9, "material": "m" * 100, "evidence": "e" * 400})
        status, body = self.post()
        self.assertEqual((status, body["activity"], len(body["material"]), len(body["evidence"])), (200, "READING", 60, 200))

    def test_a_gemini_error_is_unclear_never_500(self):
        self.session.request.side_effect = requests.Timeout()
        status, body = self.post()
        self.assertEqual((status, body["activity"], body["confidence"]), (200, "UNCLEAR", 0))

    def test_a_missing_project_is_unclear_and_skips_gemini(self):
        with patch.dict(os.environ, {"GEMINI_PROJECT_ID": ""}):
            status, body = self.post()
        self.assertEqual((status, body["activity"]), (200, "UNCLEAR"))
        self.session.request.assert_not_called()

    def test_budget(self):
        with patch.dict(os.environ, {"VISION_DAILY_BUDGET": "2"}):
            for expected in (200, 200, 429):
                if expected == 200:
                    self.answer()
                self.assertEqual(self.post()[0], expected)
            self.assertEqual(self.row()["vision_count"], 2)
            self.today = date(2026, 12, 2)
            self.answer()
            self.assertEqual(self.post()[0], 200)
            self.assertEqual((self.row()["vision_day"], self.row()["vision_count"]), ("2026-12-02", 1))

    def test_budget_is_per_device(self):
        other = DeviceRowFactory.pair(self, "desk2")
        with patch.dict(os.environ, {"VISION_DAILY_BUDGET": "1"}):
            self.answer()
            self.assertEqual(self.post()[0], 200)
            self.assertEqual(self.post()[0], 429)
            self.answer()
            self.assertEqual(self.post(thing=other)[0], 200)

    def test_reserve_never_exceeds_the_budget(self):
        table = self.tables.devices.table
        taken = sum(reserve(table, self.thing, self.today, 5) for _ in range(12))
        self.assertEqual(taken, 5)
        self.assertEqual(self.row()["vision_count"], 5)
        self.assertFalse(reserve(table, self.thing, self.today, 0))

    def test_reserve_creates_no_row_for_an_unknown_desk(self):
        self.assertFalse(reserve(self.tables.devices.table, "nobody", self.today, 5))
        self.assertIsNone(self.tables.devices.get("nobody"))

    def test_ai_images_off(self):
        self.set_family(ai_images=False)
        status, _ = self.post()
        self.assertEqual(status, 403)
        self.assertNotIn("vision_count", self.row())  # a refused request takes nothing from the budget
        self.session.request.assert_not_called()

    def test_unknown_thing(self):
        self.assertEqual(self.post(thing="nobody")[0], 403)

    def test_an_unpaired_desk(self):
        self.tables.devices.table.update_item(Key={"pk": self.thing}, UpdateExpression="REMOVE household_id")
        self.assertEqual(self.post()[0], 403)

    def test_no_thing_in_the_path(self):
        self.assertEqual(handler({"body": "{}"}, None)["statusCode"], 403)

    def test_an_invalid_body_is_422_and_never_echoes_the_image(self):
        status, body = self.post(body={"image_jpeg_b64": IMAGE, "check_id": "c1", "trigger": "T9"})
        self.assertEqual(status, 422)
        self.assertNotIn("/9j/", json.dumps(body))
        status, body = self.post(body={
            "image_jpeg_b64": IMAGE, "check_id": "c1", "trigger": "T4", "assignment_id": "a1", "context": {}, "extra": 1,
        })
        self.assertEqual(status, 422)
        self.assertNotIn("/9j/", json.dumps(body))

    def test_a_body_that_is_not_json_is_422(self):
        reply = handler({"pathParameters": {"thingId": self.thing}, "body": "not json"}, None)
        self.assertEqual(reply["statusCode"], 422)
        self.assertEqual(handler({"pathParameters": {"thingId": self.thing}}, None)["statusCode"], 422)

    def test_an_image_that_is_not_a_jpeg_is_422_and_free(self):
        for image in ("not base64!", base64.b64encode(b"GIF89a").decode(), base64.b64encode(b"\xff\xd8" + b"x" * 1_000_001).decode()):
            with self.subTest(image=image[:12]):
                status, _ = self.post(image=image)
                self.assertEqual(status, 422)
        self.assertNotIn("vision_count", self.row())

    def test_a_base64_encoded_event_body(self):
        self.answer()
        body = json.dumps({
            "image_jpeg_b64": IMAGE, "check_id": "c-1", "trigger": "T5", "assignment_id": "a1", "context": {},
        })
        reply = handler({
            "pathParameters": {"thingId": self.thing}, "isBase64Encoded": True,
            "body": base64.b64encode(body.encode()).decode(),
        }, None)
        self.assertEqual(reply["statusCode"], 200)

    def test_no_image_in_logs(self):
        self.answer()
        self.session.request.side_effect = [self.session.request.return_value, requests.Timeout()]
        with self.assertLogs(level="DEBUG") as logs:
            self.post()
            self.post()
            self.post(body={"image_jpeg_b64": IMAGE, "check_id": "c1", "trigger": "T9"})
        text = "\n".join(logs.output)
        self.assertNotIn("/9j/", text)
        self.assertNotIn("image_jpeg_b64", text)
        self.assertNotIn("never a real picture", text)
        self.assertIn("c-901", text)  # the metadata line is there
        self.assertIn("latency_ms", text)

    def test_the_metadata_line_is_emitted_when_lambda_leaves_the_root_logger_at_warning(self):
        import logging

        root = logging.getLogger()
        records: list[logging.LogRecord] = []

        class Collect(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        handler_ = Collect()
        previous = root.level
        root.setLevel(logging.WARNING)  # the Python Lambda runtime's default
        root.addHandler(handler_)
        self.addCleanup(root.removeHandler, handler_)
        self.addCleanup(root.setLevel, previous)
        self.answer()
        self.post()
        self.assertTrue(any("vision-check" in r.getMessage() and "latency_ms" in r.getMessage() for r in records))

    def test_nothing_is_stored_but_the_budget_counters(self):
        self.answer()
        before = set(self.row())
        self.post()
        self.assertEqual(set(self.row()) - before, {"vision_day", "vision_count"})
        for name in ("assignments", "windows", "timeline", "handins", "evidence", "audit"):
            self.assertEqual(self.tables.resource.Table(self.config.table_names[name]).scan()["Items"], [])


class DeviceRowFactory:
    @staticmethod
    def pair(case: VisionTests, thing: str) -> str:
        from parentsense_cloud.common.ddb import DeviceRow

        case.tables.devices.put(
            DeviceRow(thing_id=thing, household_id="h1", student_id="s2", family=default_rules(AgeProfile.lower_secondary)),
            thing,
        )
        return thing
