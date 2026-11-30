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
    "INFLUX_TOKEN": "", "BEDROCK_MODEL_ID": "", "CHAIR_ENABLED": "false",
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
        app = create_app(db_path=":memory:", mode="demo", background=False)
        for path, methods in app.openapi()["paths"].items():
            if path == "/api/export":
                continue
            for method, operation in methods.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                with self.subTest(method=method, path=path):
                    responses = operation.get("responses", {})
                    success = responses.get("200", responses.get("201", {}))
                    schema = success.get("content", {}).get("application/json", {}).get("schema")
                    self.assertTrue(schema, f"missing JSON schema for {method.upper()} {path}")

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
