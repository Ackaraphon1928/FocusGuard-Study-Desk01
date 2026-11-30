"""Exercise the public HTTP boundary using an isolated, network-disabled runtime."""

import csv
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.engine import iso
from backend.main import create_app
from test_engine import observed_desk


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_000.0
        self.env = patch.dict("os.environ", {"MQTT_ENABLED": "false", "INFLUX_URL": "", "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": ""})
        self.env.start()
        self.clock = patch("backend.main.time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.frontend = TemporaryDirectory()
        (Path(self.frontend.name) / "index.html").write_text(
            "<!doctype html><title>FocusGuard</title><div id='root'></div>", encoding="utf-8"
        )
        self.app = create_app(db_path=":memory:", mode="hardware", background=False, frontend_dir=self.frontend.name)
        self.client = TestClient(self.app).__enter__()
        self.runtime = self.app.state.runtime

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.frontend.cleanup()
        self.clock.stop()
        self.env.stop()

    def observe(self, **changes):
        self.now += 1
        for source, payload in observed_desk(**changes).items():
            # Desk sources are in-process; there is no HTTP/MQTT telemetry route.
            self.runtime.engine.step(self.now, {source: payload})
        return self.client.get("/api/state").json()

    def finish_session(self):
        self.observe()
        self.observe()
        response = self.client.post("/api/control", json={"action": "end"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["session"]["id"]

    def test_dashboard_and_live_api_are_served_from_one_application(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("FocusGuard", page.text)
        self.assertEqual(self.client.get("/src/main.tsx").status_code, 404)
        state = self.client.get("/api/state")
        self.assertEqual(state.status_code, 200)
        self.assertEqual(state.headers["cache-control"], "no-store")
        self.assertEqual(state.headers["x-content-type-options"], "nosniff")
        self.assertIsNone(state.json()["score"]["total"])
        with self.client.websocket_connect("/api/live", headers={"origin": "http://testserver"}) as socket:
            self.assertEqual(socket.receive_json()["mode"], "hardware")

    def test_missing_frontend_build_is_actionable_and_does_not_expose_sources(self):
        app = create_app(db_path=":memory:", mode="hardware", background=False,
                         frontend_dir=Path(self.frontend.name) / "missing-dist")
        with TestClient(app) as client:
            page = client.get("/")
            self.assertEqual(page.status_code, 503)
            self.assertIn("npm run build", page.text)
            self.assertEqual(client.get("/src/main.tsx").status_code, 404)
            self.assertEqual(client.get("/api/state").status_code, 200)

    def test_dotenv_paths_are_relative_to_backend_and_process_environment_takes_priority(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"FOCUSGUARD_MODE": "demo", "VISION_AUTOSTART": "false"}):
            backend = Path(directory)
            os.environ.pop("FOCUSGUARD_DB", None)
            os.environ.pop("FOCUSGUARD_FRONTEND_DIST", None)
            (backend / ".env").write_text(
                "FOCUSGUARD_MODE=hardware\nFOCUSGUARD_DB=data/test.sqlite3\nFOCUSGUARD_FRONTEND_DIST=site\n",
                encoding="utf-8",
            )
            (backend / "site").mkdir()
            (backend / "site" / "index.html").write_text("<title>Custom dashboard</title>", encoding="utf-8")
            with patch("backend.config.BACKEND_DIR", backend), TestClient(create_app(background=False)) as client:
                self.assertEqual(client.get("/api/state").json()["mode"], "demo")
                self.assertIn("Custom dashboard", client.get("/").text)
                self.assertTrue((backend / "data" / "test.sqlite3").is_file())

    def test_settings_include_quiet_level_and_reject_inverted_range(self):
        self.assertEqual(self.client.get("/api/settings").json()["quiet_dbfs"], -50.0)
        self.assertEqual(self.client.patch("/api/settings", json={"quiet_dbfs": -40}).json()["quiet_dbfs"], -40.0)
        self.assertEqual(self.client.patch("/api/settings", json={"quiet_dbfs": -10}).status_code, 422)

    def test_telemetry_reaches_rules_history_and_saved_session(self):
        self.client.patch("/api/settings", json={"posture_warning_seconds": 1})
        self.observe(posture="SLOUCH")
        self.observe(posture="SLOUCH")
        state = self.client.get("/api/state").json()
        self.assertEqual(state["sensors"]["posture"], "SLOUCH")
        self.assertTrue(state["actuators"]["buzzer"])
        events = self.client.get("/api/events").json()
        self.assertTrue(any(e["event_type"] == "POSTURE_WARNING" for e in events))
        history = self.client.get("/api/history").json()
        self.assertGreaterEqual(len(history), 2)
        self.assertEqual([p["timestamp"] for p in history], sorted(p["timestamp"] for p in history))
        self.assertEqual(history[-1]["score_version"], 2)
        self.assertEqual(history[-1]["occupancy_input"], 1)
        self.assertEqual(history[-1]["noise_dbfs"], -55)
        session = self.client.get("/api/sessions").json()[0]
        self.assertEqual(session["id"], state["session"]["id"])
        self.assertEqual(session["score_version"], 2)
        self.assertEqual(session["average_score_coverage_percent"], 100)

    def test_strict_models_and_domain_validation_return_actionable_errors(self):
        requests = [
            ("post", "/api/mode", {"mode": "cloud"}),
            ("post", "/api/control", {"action": "destroy"}),
            ("post", "/api/control", {"action": "start", "frame": "bytes"}),
            ("patch", "/api/settings", {"weights": {"lighting": 1}}),
            ("post", "/api/demo", {"scenario": "dark"}),
        ]
        for method, url, body in requests:
            with self.subTest(url=url, body=body):
                response = getattr(self.client, method)(url, json=body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("detail", response.json())
        self.assertIsNone(self.client.get("/api/state").json()["session"])
        # Lamp/fan control is removed; the warning buzzer is driven only by the rules.
        self.assertIn(self.client.post("/api/actuators", json={"buzzer": True}).status_code, {404, 405})

    def test_query_limits_missing_sessions_and_export_kind_are_validated(self):
        for url in ["/api/history?limit=0", "/api/history?minutes=0", "/api/history?minutes=nan", "/api/events?limit=5001", "/api/sessions?limit=1001", "/api/export?kind=frames", "/api/export?minutes=999999"]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 422)
        self.assertEqual(self.client.get("/api/sessions/does-not-exist").status_code, 404)
        self.assertEqual(self.client.post("/api/sessions/does-not-exist/summary").status_code, 404)

    def test_demo_mode_rejects_real_ingestion_and_hardware_rejects_scenarios(self):
        self.assertEqual(self.client.post("/api/demo", json={"scenario": "slouch"}).status_code, 422)
        response = self.client.post("/api/mode", json={"mode": "demo"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["mode"], "demo")
        self.assertTrue(all(device["simulated"] for device in response.json()["devices"]))

    def test_telemetry_route_removed(self):
        response = self.client.post("/api/telemetry", json={"topic": "pi_environment", "payload": {"temperature_c": 20}})
        self.assertIn(response.status_code, {404, 405})

    def test_foreign_origin_and_oversized_mutations_are_rejected(self):
        response = self.client.post("/api/mode", json={"mode": "demo"}, headers={"Origin": "https://untrusted.example"})
        self.assertEqual(response.status_code, 403)
        response = self.client.patch("/api/settings", content=json.dumps({"unknown": "x" * 17000}), headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.client.get("/api/state").json()["mode"], "hardware")
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/api/live", headers={"origin": "https://untrusted.example"}):
                pass

    def test_csv_exports_preserve_observations_and_escape_formula_strings(self):
        self.observe()
        event = {"id": "export-test", "event_type": "TEST", "message": "=HYPERLINK(\"https://example.invalid\")", "timestamp": iso(self.now)}
        self.runtime.store.save_event(event, self.now)
        response = self.client.get("/api/export?kind=events")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["content-type"])
        self.assertIn('filename="focusguard-events.csv"', response.headers["content-disposition"])
        rows = list(csv.DictReader(io.StringIO(response.text)))
        exported = next(row for row in rows if row["id"] == "export-test")
        self.assertTrue(exported["message"].startswith("'="))
        telemetry = self.client.get("/api/export?kind=history")
        self.assertIn("noise_dbfs", telemetry.text)
        self.assertNotIn("distance_cm", telemetry.text)
        header = telemetry.text.splitlines()[0].split(",")
        self.assertIn("lux_estimate", header)
        for accel_col in ("accel_x", "accel_y", "accel_z", "accel_dyn_g"):
            self.assertIn(accel_col, header)
        for removed in ("topic", "pressure_hpa", "lux"):
            self.assertNotIn(removed, header)
        sessions = self.client.get("/api/export?kind=sessions")
        self.assertIn("started_at", sessions.text)

    def test_consent_off_never_constructs_external_client(self):
        session_id = self.finish_session()
        self.runtime.summary.project = "test-project"
        with patch("backend.integrations.summary_client") as gemini:
            response = self.client.post(f"/api/sessions/{session_id}/summary")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()["cloud_sent"])
        self.assertEqual(response.json()["source"], "local")
        gemini.assert_not_called()

    def test_external_summary_receives_only_numeric_aggregates(self):
        session_id = self.finish_session()
        self.runtime.summary.project = "test-project"
        self.client.patch("/api/settings", json={"cloud_ai_consent": True})
        session = self.runtime.store.get_session(session_id)
        session.update(frame="private-image", audio="private-speech", user_id="private-person", note="untrusted instruction")
        self.runtime.store.save_session(session, self.now)
        service = Mock()
        service.request.return_value.json.return_value = {"candidates": [{
            "finishReason": "STOP", "content": {"parts": [{"text": "A summary of the supplied aggregate statistics."}]},
        }]}
        with patch("backend.integrations.summary_client") as gemini:
            gemini.return_value.__enter__.return_value = service
            response = self.client.post(f"/api/sessions/{session_id}/summary")
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertTrue(result["cloud_sent"])
        self.assertEqual(result["source"], "gemini")
        self.assertIn("structured_summary", result)
        self.assertEqual(result["structured_summary"]["session_id"], session_id)
        allowed = {"session_minutes", "study_condition_score", "good_posture_percent", "slouch_events",
                   "breaks", "noise_warning_minutes", "average_temperature"}
        self.assertEqual(set(result["aggregates"]), allowed)
        request = service.request.call_args.kwargs["json"]
        shared = json.loads(request["contents"][0]["parts"][0]["text"])
        self.assertEqual(shared, result["aggregates"])
        self.assertEqual(set(shared), allowed)
        self.assertTrue(all(value is None or isinstance(value, (float, int)) for value in shared.values()))
        self.assertNotIn("private-", json.dumps(request))

    def test_provider_failure_falls_back_without_breaking_monitoring(self):
        session_id = self.finish_session()
        self.runtime.summary.project = "test-project"
        self.client.patch("/api/settings", json={"cloud_ai_consent": True})
        with patch("backend.integrations.summary_client", side_effect=TimeoutError("unavailable")):
            response = self.client.post(f"/api/sessions/{session_id}/summary")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["source"], "local")
        self.assertIn("monitoring continues", response.json()["note"])
        state = self.observe(noise_dbfs=-61)
        self.assertEqual(state["sensors"]["noise_dbfs"], -61)
        self.assertEqual(state["health"]["ai"], "offline")

    def test_evaluation_does_not_invent_hardware_measurements(self):
        metrics = self.client.get("/api/evaluation").json()
        self.assertIsNone(metrics["posture_accuracy"])
        self.assertNotIn("distance_mae_cm", metrics)
        self.assertIsNone(metrics["ingestion_latency_ms"]["mean"])
        self.assertEqual(metrics["ingestion_latency_ms"]["samples"], 0)

    def test_workspace_filter_applies_before_limits_and_exports(self):
        hardware_id = self.finish_session()
        self.client.post("/api/mode", json={"mode": "demo"})
        self.now += 1
        self.client.post("/api/demo", json={"scenario": "normal"})
        for i in range(250):
            self.runtime.engine.event("DEMO_EVENT", "Simulated event.", self.now + i / 1000)
        for kind in ("history", "sessions", "events"):
            with self.subTest(kind=kind):
                response = self.client.get(f"/api/{kind}?mode=hardware&limit=1")
                self.assertEqual(response.status_code, 200, response.text)
                rows = response.json()
                self.assertEqual(len(rows), 1)
                self.assertTrue(all(row["mode"] == "hardware" for row in rows))
                exported = self.client.get(f"/api/export?kind={kind}&mode=hardware")
                csv_rows = list(csv.DictReader(io.StringIO(exported.text)))
                self.assertTrue(csv_rows)
                self.assertTrue(all(row["mode"] == "hardware" for row in csv_rows))
        self.assertEqual(self.client.get("/api/sessions?mode=hardware&limit=1").json()[0]["id"], hardware_id)
        self.assertEqual(self.client.get("/api/history?mode=invalid").status_code, 422)

    def test_session_end_creates_local_summary_automatically_without_cloud_client(self):
        self.runtime.summary.project = "configured-but-no-consent"
        with patch("backend.integrations.summary_client") as gemini:
            session_id = self.finish_session()
            self.client.portal.call(self.runtime.wait_summaries)
        saved = self.client.get(f"/api/sessions/{session_id}").json()
        self.assertTrue(saved["summary"])
        self.assertEqual(saved["summary_source"], "local")
        gemini.assert_not_called()

    def test_new_events_are_enqueued_for_influx_once(self):
        # A truthy mock thread enables the bounded queue without starting I/O.
        self.runtime.influx.thread = Mock()
        event = self.runtime.engine.event("POSTURE_WARNING", "A test warning.", self.now)
        self.client.portal.call(self.runtime.process_events)
        self.client.portal.call(self.runtime.process_events)
        queued = [point for point in self.runtime.influx.pending if point.get("id") == event["id"]]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["measurement"], "desk_events")
        self.assertEqual(queued[0]["mode"], "hardware")

    def test_each_sample_path_enqueues_influx_once(self):
        # Influx is a sample listener: every recorded point reaches it exactly once,
        # whichever path stepped the engine. The chair adapter reads its own clock.
        runtime = self.runtime
        calls = []

        def sample_rows():
            return runtime.store.connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0]

        def drive(action):
            self.now += 1  # samples are limited to one per second; each path makes one
            before_rows, before_calls = sample_rows(), len(calls)
            action()
            self.assertEqual(sample_rows() - before_rows, 1)
            self.assertEqual(len(calls) - before_calls, 1)

        vision = {"person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18, "vision_available": True}
        with patch.object(runtime.influx, "enqueue", side_effect=calls.append), \
                patch("backend.chair.time.time", side_effect=lambda: self.now):
            drive(lambda: self.client.portal.call(runtime.tick))
            runtime.camera_mode = "hardware"
            drive(lambda: runtime._receive_vision_metadata(vision))
            drive(lambda: runtime.chair._feed(
                lambda: runtime.engine.ingest_internal("smartchair", {"occupied": 1}, self.now, captured=self.now)))
        self.assertEqual([call["timestamp"] for call in calls], [iso(self.now - 2), iso(self.now - 1), iso(self.now)])
        self.assertEqual(runtime.store.history()[-3:], calls)

    def test_sessions_reportable_only_filters_micro_sessions(self):
        short_id = self.finish_session()
        all_sessions = self.client.get("/api/sessions").json()
        self.assertEqual(len(all_sessions), 1)
        self.assertEqual(all_sessions[0]["id"], short_id)
        self.assertIs(all_sessions[0]["reportable"], False)
        self.assertEqual(self.client.get("/api/sessions?reportable_only=true").json(), [])

        # Clear auto_suppressed via brief vacancy, then accumulate >= 60 s of sitting.
        self.observe(occupied=0, person_detected=False, posture="NO_PERSON")
        self.observe()
        for _ in range(6):
            self.now += 12
            self.runtime.engine.step(self.now, observed_desk())
        long_id = self.client.post("/api/control", json={"action": "end"}).json()["session"]["id"]

        all_sessions = self.client.get("/api/sessions").json()
        self.assertEqual({s["id"] for s in all_sessions}, {short_id, long_id})
        reportable = self.client.get("/api/sessions?reportable_only=true").json()
        self.assertEqual([s["id"] for s in reportable], [long_id])
        self.assertIs(reportable[0]["reportable"], True)


if __name__ == "__main__":
    unittest.main()
