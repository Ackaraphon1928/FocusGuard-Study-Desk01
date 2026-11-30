"""Contract checks for the Pi's existing JSON API."""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.vision.posture import PostureClassifier

FIXTURES = Path(__file__).parent / "fixtures" / "openapi_golden"
PATHS = {
    "state": "/api/state",
    "settings": "/api/settings",
    "sessions": "/api/sessions",
    "events": "/api/events",
    "history": "/api/history?minutes=5",
    "metrics": "/api/metrics",
    "vision": "/api/vision/status",
}
ENV = {
    "HARDWARE_PROFILE": "none", "MQTT_ENABLED": "false", "INFLUX_URL": "",
    "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": "", "CHAIR_ENABLED": "false",
    "VISION_AUTOSTART": "false",
}


def stable(value):
    """Normalize generated IDs while retaining response fields and other values."""
    if isinstance(value, list):
        return [stable(item) for item in value]
    if isinstance(value, dict):
        return {key: stable(item) for key, item in value.items()}
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{12}|[0-9a-f]{32}", value):
        return "<generated-id>"
    return value


def capture(*, chair=False):
    with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV), patch("backend.main.time.time", return_value=1000.0):
        app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
        with TestClient(app) as client:
            if chair:
                adapter = app.state.runtime.chair
                adapter._status = "connected"
                original = adapter.snapshot
                adapter.snapshot = lambda: {**original(), "status": "connected", "last_fact": {"type": "OCCUPIED", "occupied": True, "boot_id": "0000000000000001", "seq": 1}, "battery_mv": 3900}
            result = {}
            for name, path in PATHS.items():
                response = client.get(path)
                if response.status_code != 200:
                    raise AssertionError(f"{path}: {response.status_code} {response.text}")
                result[name] = stable(response.json())
            return result


class OpenApiTests(unittest.TestCase):
    def test_every_json_route_declares_a_response(self):
        for parentsense in (False, True):  # the exported document is the ParentSense-enabled one
            app = create_app(db_path=":memory:", mode="demo", background=False, parentsense=parentsense)
            for path, methods in app.openapi()["paths"].items():
                if path == "/api/export":
                    continue
                for method, operation in methods.items():
                    if method not in {"get", "post", "put", "patch", "delete"}:
                        continue
                    with self.subTest(method=method, path=path, parentsense=parentsense):
                        responses = operation.get("responses", {})
                        operation_id = operation.get("operationId")
                        if operation_id in {"setPin", "cancelHandin", "deleteHandinPage", "disputeEvidence"}:
                            self.assertNotIn("content", responses["204"])
                            continue
                        success = responses.get("200", responses.get("201", responses.get("202", {})))
                        if operation_id in {"getHandinPage", "getHandinPreview", "getEvidenceImage"}:
                            self.assertEqual(
                                success["content"]["image/jpeg"]["schema"],
                                {"type": "string", "format": "binary"},
                            )
                            continue
                        schema = success.get("content", {}).get("application/json", {}).get("schema")
                        self.assertTrue(schema, f"missing JSON schema for {method.upper()} {path}")

    def test_settings_response_lists_defaulted_fields_as_required(self):
        schema = create_app(db_path=":memory:", mode="demo", background=False).openapi()
        settings = schema["components"]["schemas"]["Settings"]
        self.assertEqual(set(settings["required"]), set(settings["properties"]))

    def test_live_camera_observation_keeps_all_classifier_fields(self):
        fixture = Path(__file__).parent.parent / "evaluation/fixtures/pc-dataset.landmarks.json"
        image = next(item for item in json.loads(fixture.read_text())["images"] if item["filename"] == "GOOD.png")
        classifier = PostureClassifier(view="front")
        result = classifier.update({**image, "timestampMs": 67})
        self.assertIsNotNone(result["geometry"])
        observation = {"type": "result", "result": result, "landmarks": [], "people": 1,
                       "fps": 15.0, "inferenceMs": 12.5, "width": image["width"], "height": image["height"]}
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                vision = app.state.runtime.vision_input
                snapshot = vision.snapshot()
                snapshot["status"] = "running"
                snapshot["observation"] = observation
                with patch.object(vision, "snapshot", return_value=snapshot):
                    response = client.get("/api/vision/status")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["observation"], observation)

    def test_old_saved_records_remain_readable(self):
        old_session = {"id": "old-session", "mode": "hardware", "vision_source": "hardware_camera", "end_reason": "backend_restart"}
        old_event = {"id": "old-event", "mode": "hardware", "vision_source": "hardware_camera"}
        old_sample = {"mode": "hardware", "vision_source": "hardware_camera"}
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                store = app.state.runtime.store
                with store.connection:
                    store.connection.execute("INSERT INTO sessions VALUES(?,?,?)", (old_session["id"], 1000, json.dumps(old_session)))
                    store.connection.execute("INSERT INTO events VALUES(?,?,?)", (old_event["id"], 1000, json.dumps(old_event)))
                    store.connection.execute("INSERT INTO samples(ts,mode,session_id,data) VALUES(?,?,?,?)", (1000, "hardware", old_session["id"], json.dumps(old_sample)))
                with patch("backend.main.time.time", return_value=1000):
                    for path, expected in (("/api/sessions?mode=hardware", [old_session]),
                                           ("/api/sessions/old-session", old_session),
                                           ("/api/events?mode=hardware", [old_event]),
                                           ("/api/history?mode=hardware", [old_sample])):
                        with self.subTest(path=path):
                            response = client.get(path)
                            self.assertEqual(response.status_code, 200, response.text)
                            self.assertEqual(response.json(), expected)
                complete = json.loads((FIXTURES / "demo.json").read_text())["state"]["session"]
                complete["id"] = "extended-session"
                complete["legacy_extension"] = {"kept": True}
                with store.connection:
                    store.connection.execute("INSERT INTO sessions VALUES(?,?,?)", (complete["id"], 1001, json.dumps(complete)))
                self.assertEqual(client.get("/api/sessions/extended-session").json(), complete)

    def test_legacy_current_mode_events_survive_state_and_mutations(self):
        old_event = {"id": "old-demo-event", "mode": "demo", "event_type": "OLD", "timestamp": "1970-01-01T00:16:40Z", "extra": {"kept": True}}
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                store = app.state.runtime.store
                with store.connection:
                    store.connection.execute("INSERT INTO events VALUES(?,?,?)", (old_event["id"], 1000, json.dumps(old_event)))
                for method, path, body in (("get", "/api/state", None),
                                           ("post", "/api/control", {"action": "pause"}),
                                           ("post", "/api/demo", {"scenario": "normal"}),
                                           ("post", "/api/demo/vision-source", {"source": "simulated"}),
                                           ("post", "/api/mode", {"mode": "demo"})):
                    with self.subTest(path=path):
                        response = client.request(method, path, json=body)
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertIn(old_event, response.json()["events"])

    def test_state_preserves_runtime_extensions(self):
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                runtime = app.state.runtime
                state = runtime.state()
                state["chair"]["future_counter"] = 42
                state["vision_runtime"]["future_status"] = {"kept": True}
                with patch.object(runtime, "state", return_value=state):
                    response = client.get("/api/state")
                self.assertEqual(response.json()["chair"]["future_counter"], 42)
                self.assertEqual(response.json()["vision_runtime"]["future_status"], {"kept": True})

    def test_legacy_session_summary_without_vision_source(self):
        session = json.loads((FIXTURES / "demo.json").read_text())["state"]["session"]
        session.pop("vision_source")
        session.pop("structured_summary", None)
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                app.state.runtime.store.save_session(session, session["started_epoch"])
                response = client.post(f"/api/sessions/{session['id']}/summary")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["structured_summary"]["vision_source"], "unknown")
                self.assertTrue(app.state.runtime.store.get_session(session["id"])["summary"])

    def test_summary_does_not_report_unrelated_missing_keys_as_missing_session(self):
        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, ENV):
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app, raise_server_exceptions=False) as client:
                with patch.object(app.state.runtime.summary, "generate", side_effect=KeyError("other field")):
                    response = client.post("/api/sessions/existing/summary")
                self.assertEqual(response.status_code, 500)

    def test_state_and_lists_unchanged(self):
        for name, chair in (("demo", False), ("chair", True)):
            with self.subTest(mode=name):
                expected = json.loads((FIXTURES / f"{name}.json").read_text())
                self.assertEqual(capture(chair=chair), expected)

    def test_committed_openapi_is_fresh(self):
        from backend.openapi import export

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "openapi.json"
            export(output)
            self.assertEqual(output.read_bytes(), (Path(__file__).parent.parent / "frontend" / "openapi.json").read_bytes())


if __name__ == "__main__":
    unittest.main()
