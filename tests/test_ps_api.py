"""The ParentSense API served by the real app: lifecycle, window lock, Console PIN, runtime cadence."""

import logging
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.parentsense.clock import FixedClock
from backend.parentsense.handin.page import PageCrop
from backend.parentsense.runtime import ParentSenseRuntime
from backend.engine import FocusGuardEngine
from backend.storage import Store
from tests.test_engine import observed_desk
from tests.test_ps_crop import PillowCodec

FIXTURE = Path(__file__).parent / "fixtures" / "assignments_demo.json"
READ, MATH = "a-demo-read", "a-demo-math"
ENV = {
    "HARDWARE_PROFILE": "none", "MQTT_ENABLED": "false", "INFLUX_URL": "", "INFLUX_TOKEN": "",
    "GEMINI_SUMMARY_PROJECT": "", "CHAIR_ENABLED": "false", "VISION_AUTOSTART": "false",
    "PARENTSENSE_ENABLED": "true", "PARENTSENSE_ASSUME_CLOCK_SYNCED": "true",
    "PARENTSENSE_ASSIGNMENTS_FIXTURE": str(FIXTURE), "PARENTSENSE_DEV": "true",
}


class ApiCase(unittest.TestCase):
    mode = "hardware"
    start_time = 1_000.0
    env: dict[str, str] = {}

    def setUp(self) -> None:
        self.now = self.start_time
        patcher = patch.dict(os.environ, {**ENV, **self.env})
        patcher.start()
        self.addCleanup(patcher.stop)
        clock = patch("backend.main.time.time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        frontend = tempfile.TemporaryDirectory()
        self.addCleanup(frontend.cleanup)
        self.app = create_app(db_path=":memory:", mode=self.mode, background=False, frontend_dir=frontend.name)
        self.client = TestClient(self.app).__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.runtime = self.app.state.runtime
        self.ps = self.runtime.parentsense

    def tick(self, seconds: int = 1, *, desk: bool = False) -> None:
        """Advance the patched wall clock one second at a time and run the real runtime tick."""
        for _ in range(seconds):
            self.now += 1
            if desk:
                for source, payload in observed_desk().items():
                    self.runtime.engine.step(self.now, {source: payload})
            self.client.portal.call(self.runtime.tick)

    def start(self, assignment_id: str = READ) -> Any:
        return self.client.post(f"/api/assignments/{assignment_id}/start")


class Lifecycle(ApiCase):
    def test_handin_media_stays_inside_capture_mode(self) -> None:
        self.assertEqual(self.start(MATH).status_code, 200)
        frame = np.full((150, 240, 3), 255, np.uint8)
        crop = PageCrop(frame, ((0, 0), (239, 0), (239, 149), (0, 149)))
        path = f"/api/assignments/{MATH}/handin"
        self.assertEqual(self.client.post(path, json={"method": "file"}).status_code, 422)
        self.assertEqual(self.client.get("/api/handin/preview").status_code, 409)
        with (
            patch.object(self.ps, "handin_frame", return_value=frame),
            patch.object(self.ps.handin, "_page_detector", return_value=crop),
            patch.object(self.ps.handin, "_face_detector", return_value=False),
            patch.object(self.ps.handin, "_codec", PillowCodec()),
        ):
            view = self.client.post(path, json={"method": "photo"})
            self.assertEqual(view.status_code, 200, view.text)
            url = f"/api/handin/{view.json()['handin_id']}"
            self.assertEqual(self.client.post(path, json={"method": "photo"}).status_code, 409)
            self.assertEqual(self.client.post("/api/vision/preview", json={"enabled": True}).status_code, 423)
            self.assertEqual(self.client.get("/api/handin/preview").headers["content-type"], "image/jpeg")
            self.assertEqual(self.client.post(f"{url}/capture").json()["pages"], 1)
            self.assertEqual(
                self.client.get(f"{url}/pages/1", headers={"origin": "https://example.test"}).status_code,
                403,
            )
            page = self.client.get(f"{url}/pages/1")
            self.assertEqual(page.headers["cache-control"], "no-store")
            self.assertTrue(page.content.startswith(b"\xff\xd8"))
            self.assertEqual(self.client.delete(path).status_code, 204)
            self.assertEqual(self.client.get(f"{url}/pages/1").status_code, 404)
            self.assertEqual(self.client.get("/api/handin/preview").status_code, 409)

    def test_list_and_start(self) -> None:
        listed = self.client.get("/api/assignments")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual({a["assignment_id"] for a in listed.json()}, {READ, MATH})
        started = self.start()
        self.assertEqual((started.status_code, started.json()["state"]), (200, "ACTIVE"))
        self.tick(5)
        ledger = self.client.get(f"/api/assignments/{READ}/ledger")
        self.assertEqual(ledger.status_code, 200)
        self.assertEqual(sum(ledger.json()["totals"]["seconds"].values()), 5)
        view = next(a for a in self.client.get("/api/assignments").json() if a["assignment_id"] == READ)
        self.assertEqual(view["current"]["elapsed_seconds"], 5)
        self.assertEqual(view["current"]["remaining_seconds"], 30 * 60 - 5)

    def test_assignment_view_carries_the_fetched_description(self) -> None:
        def description(assignment_id: str) -> object:
            listed = self.client.get("/api/assignments").json()
            return next(a for a in listed if a["assignment_id"] == assignment_id)["description"]

        self.assertIsNone(description(READ))
        self.ps.store.set_kv(f"assignment_brief:{READ}", '{"description": "Read pages 3 to 9."}')
        self.assertEqual(description(READ), "Read pages 3 to 9.")
        self.assertIsNone(description(MATH))
        self.assertEqual(self.start().json()["description"], "Read pages 3 to 9.")
        self.ps.store.set_kv(f"assignment_brief:{READ}", '{"description": null}')
        self.assertIsNone(description(READ))

    def test_two_tabs_start(self) -> None:
        self.assertEqual(self.start(READ).status_code, 200)
        self.assertEqual(self.start(MATH).status_code, 409)
        self.assertEqual(self.start(READ).status_code, 409)
        active = [t for t in self.ps.store.transitions(READ) if t.to_state == "ACTIVE"]
        self.assertEqual(len(active), 1)

    def test_pause_resume_finish_and_errors(self) -> None:
        self.assertEqual(self.client.post("/api/assignments/nope/start").status_code, 404)
        self.assertEqual(self.client.get("/api/assignments/nope/ledger").status_code, 404)
        self.assertEqual(self.client.post(f"/api/assignments/{READ}/pause").status_code, 409)
        self.start()
        self.assertEqual(self.client.post(f"/api/assignments/{READ}/pause").json()["state"], "PAUSED")
        self.assertEqual(self.client.post(f"/api/assignments/{READ}/resume").json()["state"], "ACTIVE")
        self.assertEqual(self.client.post(f"/api/assignments/{READ}/finish").json()["state"], "FINISHED")
        self.assertEqual(self.client.post(f"/api/assignments/{MATH}/finish").status_code, 409)

    def test_mark_seen_and_unstarted_ledger(self) -> None:
        seen = self.client.post(f"/api/assignments/{MATH}/seen")
        self.assertEqual(seen.status_code, 200)
        self.assertIsNotNone(seen.json()["seen_at"])
        self.assertIsNone(seen.json()["ledger"])
        empty = self.client.get(f"/api/assignments/{MATH}/ledger").json()
        self.assertEqual(sum(empty["totals"]["seconds"].values()), 0)
        self.assertEqual(empty["runs"], [])

    def test_family_guardian_and_pairing_views(self) -> None:
        rules = self.client.get("/api/family-rules").json()
        self.assertEqual(rules, {"rules": None, "locked": False, "paired": False})
        guardian = self.client.get("/api/guardian-view").json()
        self.assertFalse(guardian["sharing_paused"])
        self.assertIsNone(guardian["active"])
        self.assertTrue(any(line.startswith("Assignment status") for line in guardian["shares"]))
        self.assertFalse(any("chair" in line.lower() for line in guardian["shares"]))
        self.start()
        self.assertTrue(self.client.get("/api/family-rules").json()["locked"])
        guardian = self.client.get("/api/guardian-view").json()
        self.assertEqual(guardian["active"]["assignment_id"], READ)
        self.assertTrue(any("chair" in line.lower() for line in guardian["shares"]))
        pairing = self.client.get("/api/pairing").json()
        self.assertEqual(pairing["paired"], False)
        self.assertIsNone(pairing["code"])


class WindowLock(ApiCase):
    def test_lock_blocks_mode_and_preview(self) -> None:
        self.start()
        self.assertEqual(self.client.post("/api/mode", json={"mode": "demo"}).status_code, 423)
        blocked = self.client.post("/api/vision/preview", json={"enabled": True})
        self.assertEqual((blocked.status_code, blocked.json()), (423, {"detail": "Locked during an assignment"}))
        for path, body in (("/api/demo", {"scenario": "normal"}), ("/api/demo/vision-source", {"source": "simulated"}),
                           ("/api/vision/input", {"mode": "python_backend"})):
            self.assertEqual(self.client.post(path, json=body).status_code, 423, path)
        self.tick(3, desk=True)
        totals = self.client.get(f"/api/assignments/{READ}/ledger").json()["totals"]
        self.assertGreaterEqual(totals["unverified_by_reason"]["lock_violation"], 1)
        self.client.post(f"/api/assignments/{READ}/finish")
        self.assertEqual(self.client.post("/api/mode", json={"mode": "demo"}).status_code, 200)

    def test_settings_patch_during_assignment(self) -> None:
        self.start()
        self.assertEqual(self.client.patch("/api/settings", json={"buzzer_enabled": False}).status_code, 200)
        locked = self.client.patch("/api/settings", json={"confidence_min": 0.5})
        self.assertEqual(locked.status_code, 423)

    def test_locked_even_for_admin(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.start()
        self.assertEqual(self.client.post("/api/admin/unlock", json={"pin": "123456"}).status_code, 423)

    def test_refused_unlock_is_not_a_violation(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.start()
        self.client.post("/api/admin/unlock", json={"pin": "123456"})
        self.tick(2, desk=True)
        ledger = self.ps.manager.ledger(READ)
        assert ledger is not None
        self.assertEqual(ledger.lock_violations, 0)
        totals = self.client.get(f"/api/assignments/{READ}/ledger").json()["totals"]
        self.assertEqual(totals["unverified_by_reason"]["lock_violation"], 0)
        self.assertEqual(self.client.post("/api/mode", json={"mode": "demo"}).status_code, 423)  # a real one still counts
        self.assertEqual(ledger.lock_violations, 1)

    def violations(self) -> int:
        ledger = self.ps.manager.ledger(READ)
        assert ledger is not None
        return ledger.lock_violations

    def test_the_vision_controls_are_locked_and_counted(self) -> None:
        self.start()
        for path, body in (("/api/vision/start", {}), ("/api/vision/stop", {}),
                           ("/api/vision/view", {"view": "front"})):
            before = self.violations()
            with patch.object(self.runtime, "start_vision") as start_vision, patch.object(self.runtime, "stop_vision") as stop_vision:
                response = self.client.post(path, json=body)
            self.assertEqual((response.status_code, response.json()), (423, {"detail": "Locked during an assignment"}), path)
            self.assertEqual(self.violations(), before + 1, path)
            start_vision.assert_not_called()
            stop_vision.assert_not_called()

    def test_the_vision_controls_work_outside_a_window(self) -> None:
        snapshot = self.runtime.vision_input.snapshot()
        with patch.object(self.runtime, "start_vision", return_value=snapshot):
            self.assertEqual(self.client.post("/api/vision/start", json={}).status_code, 200)
        self.assertEqual(self.client.post("/api/vision/stop", json={}).status_code, 200)
        self.assertEqual(self.client.post("/api/vision/view", json={"view": "front"}).status_code, 200)
        self.assertNotEqual(self.client.post("/api/vision/calibrate", json={}).status_code, 423)

    def test_calibrating_is_allowed_during_a_window_and_is_not_a_violation(self) -> None:
        with patch.object(self.runtime.vision, "calibrate") as calibrate:
            outside = self.client.post("/api/vision/calibrate", json={})
            self.assertEqual(outside.status_code, 200)
            self.start()
            before = self.violations()
            during = self.client.post("/api/vision/calibrate", json={})
        self.assertEqual((during.status_code, during.json()), (200, outside.json()))
        self.assertEqual(calibrate.call_count, 2)
        self.assertEqual(self.violations(), before)

    def test_turning_the_preview_off_is_never_a_violation(self) -> None:
        self.client.post("/api/vision/preview", json={"enabled": True})
        self.start()
        self.assertEqual(self.runtime.vision.snapshot()["previewEnabled"], False)  # the start turned it off
        off = self.client.post("/api/vision/preview", json={"enabled": False})
        self.assertEqual((off.status_code, off.json()["previewEnabled"]), (200, False))
        self.assertEqual(self.violations(), 0)
        on = self.client.post("/api/vision/preview", json={"enabled": True})
        self.assertEqual(on.status_code, 423)
        self.assertEqual(self.violations(), 1)

    def test_a_mode_request_for_the_mode_in_use_is_not_a_violation(self) -> None:
        self.start()
        same = self.client.post("/api/mode", json={"mode": self.runtime.engine.mode})
        self.assertEqual(same.status_code, 200)
        self.assertEqual(self.violations(), 0)
        self.assertEqual(self.client.post("/api/mode", json={"mode": "demo"}).status_code, 423)
        self.assertEqual(self.violations(), 1)

    def test_the_preview_stream_is_refused_without_a_violation(self) -> None:
        self.start()
        stream = self.client.get("/api/vision/preview.mjpeg")
        self.assertEqual((stream.status_code, stream.json()), (423, {"detail": "Locked during an assignment"}))
        self.assertEqual(self.violations(), 0)

    def test_the_preview_stream_still_needs_the_preview_outside_a_window(self) -> None:
        self.assertEqual(self.client.get("/api/vision/preview.mjpeg").status_code, 409)

    def test_a_pin_cannot_be_set_in_a_window(self) -> None:
        self.start()
        refused = self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.assertEqual((refused.status_code, refused.json()), (423, {"detail": "Locked during an assignment"}))
        self.assertFalse(self.ps.pins.is_set())
        self.assertEqual(self.violations(), 0)
        self.client.post(f"/api/assignments/{READ}/finish")
        self.assertEqual(self.client.post("/api/admin/pin", json={"pin": "123456"}).status_code, 204)

    def test_routes_open_outside_assignments(self) -> None:
        self.assertEqual(self.client.post("/api/demo", json={"scenario": "normal"}).status_code, 422)  # demo needs demo mode, not the lock
        self.assertEqual(self.client.patch("/api/settings", json={"confidence_min": 0.5}).status_code, 200)


class FullObjectSettingsPatch(ApiCase):
    """The Console PATCHes the whole Settings object: only values that really change count (spec §8.2)."""

    def current(self) -> dict[str, Any]:
        return self.client.get("/api/settings").json()

    def violations(self) -> int:
        ledger = self.ps.manager.ledger(READ)
        assert ledger is not None
        return ledger.lock_violations

    def test_a_comfort_change_in_a_full_patch_passes_during_a_window(self) -> None:
        self.start()
        body = {**self.current(), "break_interval_minutes": 40.0}
        saved = self.client.patch("/api/settings", json=body)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["break_interval_minutes"], 40.0)
        self.assertEqual(self.current()["break_interval_minutes"], 40.0)
        self.assertEqual(self.violations(), 0)

    def test_a_real_engine_change_in_a_full_patch_is_locked_and_counted(self) -> None:
        self.start()
        before = self.current()
        locked = self.client.patch("/api/settings", json={**before, "confidence_min": 0.5, "buzzer_enabled": False})
        self.assertEqual((locked.status_code, locked.json()), (423, {"detail": "Locked during an assignment"}))
        self.assertEqual(self.violations(), 1)
        self.assertEqual(self.current(), before)

    def test_a_nested_engine_change_is_locked(self) -> None:
        self.start()
        weights = {"noise": 0.4, "temperature": 0.2, "humidity": 0.1, "posture": 0.3}
        locked = self.client.patch("/api/settings", json={**self.current(), "weights": weights})
        self.assertEqual(locked.status_code, 423)
        self.assertEqual(self.violations(), 1)

    def test_a_full_patch_outside_a_window_needs_the_pin_only_for_real_engine_changes(self) -> None:
        self.assertEqual(self.client.post("/api/admin/pin", json={"pin": "123456"}).status_code, 204)
        body = {**self.current(), "warm_warning_c": 28.0}
        self.assertEqual(self.client.patch("/api/settings", json=body).status_code, 200)
        denied = self.client.patch("/api/settings", json={**body, "confidence_min": 0.5})
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(self.current()["confidence_min"], 0.6)
        self.assertEqual(self.client.post("/api/admin/unlock", json={"pin": "123456"}).status_code, 200)
        self.assertEqual(self.client.patch("/api/settings", json={**body, "confidence_min": 0.5}).status_code, 200)

    def test_an_equal_value_of_another_numeric_type_is_not_a_change(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        current = self.current()
        self.assertEqual(current["occupancy_end_minutes"], 15.0)
        body = {**current, "occupancy_end_minutes": 15, "weights": {**current["weights"], "noise": 0.3}}
        self.assertEqual(self.client.patch("/api/settings", json={**body, "buzzer_enabled": False}).status_code, 200)
        self.start()
        again = {**body, "buzzer_enabled": True}
        self.assertEqual(self.client.patch("/api/settings", json=again).status_code, 200)
        self.assertEqual(self.violations(), 0)

    def test_an_invalid_engine_value_in_a_window_is_still_locked(self) -> None:
        self.start()
        for body in ({"confidence_min": 99}, {"confidence_min": "high"}, {"no_such_setting": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.client.patch("/api/settings", json={**self.current(), **body}).status_code, 423)
        self.assertEqual(self.violations(), 3)

    def test_an_invalid_value_outside_a_window_fails_as_before(self) -> None:
        invalid = self.client.patch("/api/settings", json={"confidence_min": 99})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(self.client.patch("/api/settings", json={"no_such_setting": 1}).status_code, 422)
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.assertEqual(self.client.patch("/api/settings", json={"confidence_min": 99}).status_code, 401)
        self.assertEqual(self.client.patch("/api/settings", json={"break_interval_minutes": 9999}).status_code, 422)


class Pin(ApiCase):
    def test_pin_flow(self) -> None:
        self.assertFalse(self.client.get("/api/pairing").json()["pin_set"])
        self.assertEqual(self.client.post("/api/admin/pin", json={"pin": "123456"}).status_code, 204)
        self.assertTrue(self.client.get("/api/pairing").json()["pin_set"])
        self.assertEqual(self.client.post("/api/admin/pin", json={"pin": "654321"}).status_code, 409)
        self.assertEqual(self.client.post("/api/admin/unlock", json={"pin": "000000"}).status_code, 401)
        patch_body = {"confidence_min": 0.5}
        denied = self.client.patch("/api/settings", json=patch_body)
        self.assertEqual((denied.status_code, "ps_admin" in self.client.cookies), (401, False))
        self.assertEqual(self.client.patch("/api/settings", json={"buzzer_enabled": True}).status_code, 200)
        unlocked = self.client.post("/api/admin/unlock", json={"pin": "123456"})
        self.assertEqual(unlocked.status_code, 200)
        self.assertIn("expires_at", unlocked.json())
        cookie = unlocked.headers["set-cookie"].lower()
        for part in ("httponly", "samesite=strict", "path=/api", "max-age=600"):
            self.assertIn(part, cookie)
        self.assertNotIn("secure", cookie.replace("samesite", ""))
        self.assertEqual(self.client.patch("/api/settings", json=patch_body).status_code, 200)

    def test_unlock_without_a_pin_is_409_and_not_a_wrong_try(self) -> None:
        for _ in range(8):
            refused = self.client.post("/api/admin/unlock", json={"pin": "000000"})
            self.assertEqual((refused.status_code, refused.json()), (409, {"detail": "No PIN set"}))
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.assertEqual(self.client.post("/api/admin/unlock", json={"pin": "123456"}).status_code, 200)

    def test_unlock_outcomes_are_logged_without_the_pin(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        with self.assertLogs("backend.parentsense.api", logging.INFO) as logs:
            self.client.post("/api/admin/unlock", json={"pin": "654321"})
            self.client.post("/api/admin/unlock", json={"pin": "123456"})
        text = "\n".join(logs.output)
        self.assertIn("wrong PIN", text)
        self.assertIn("unlocked", text)
        self.assertNotIn("123456", text)
        self.assertNotIn("654321", text)

    def test_lockout_is_logged(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        with self.assertLogs("backend.parentsense.api", logging.INFO) as logs:
            for _ in range(5):
                self.client.post("/api/admin/unlock", json={"pin": "000000"})
        self.assertTrue(any("too many" in line for line in logs.output))

    def test_lockout_is_429(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        codes = [self.client.post("/api/admin/unlock", json={"pin": "000000"}).status_code for _ in range(5)]
        self.assertEqual(codes, [401, 401, 401, 401, 429])
        self.assertEqual(self.client.post("/api/admin/unlock", json={"pin": "123456"}).status_code, 429)


class FileBacked(unittest.TestCase):
    """Both stores open one SQLite file (the real deployment), not two in-memory databases."""

    def test_start_tick_ledger_and_finish_share_one_database(self) -> None:
        clock = [1_000.0]
        with (
            patch.dict(os.environ, {**ENV, "PARENTSENSE_ASSIGNMENTS_FIXTURE": str(FIXTURE)}),
            patch("backend.main.time.time", side_effect=lambda: clock[0]),
            tempfile.TemporaryDirectory() as frontend,
            tempfile.TemporaryDirectory() as data,
        ):
            path = Path(data) / "focusguard.db"
            app = create_app(db_path=path, mode="hardware", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                runtime = app.state.runtime
                self.assertEqual(client.post(f"/api/assignments/{READ}/start").json()["state"], "ACTIVE")
                for _ in range(12):
                    clock[0] += 1
                    client.portal.call(runtime.tick)
                ledger = client.get(f"/api/assignments/{READ}/ledger").json()
                self.assertEqual(sum(ledger["totals"]["seconds"].values()), 12)
                self.assertEqual(client.post(f"/api/assignments/{READ}/finish").json()["state"], "FINISHED")
            with closing(sqlite3.connect(path)) as db:  # the backend's own tables and ParentSense's, one file
                tables = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                states = dict(db.execute("SELECT id, state FROM ps_assignments").fetchall())
                transitions = db.execute("SELECT to_state FROM ps_transitions WHERE assignment_id=? ORDER BY seq", (READ,)).fetchall()
            self.assertLessEqual({"samples", "events", "ps_assignments", "ps_ledger"}, tables)
            self.assertEqual(states[READ], "FINISHED")
            self.assertEqual(transitions, [("ACTIVE",), ("FINISHED",)])


class Disabled(unittest.TestCase):
    def test_disabled_by_default(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("PARENTSENSE_")}
        env.update(HARDWARE_PROFILE="none", MQTT_ENABLED="false", INFLUX_URL="", INFLUX_TOKEN="", GEMINI_SUMMARY_PROJECT="")
        with patch.dict(os.environ, env, clear=True), tempfile.TemporaryDirectory() as frontend:
            app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/assignments").status_code, 404)
                self.assertIsNone(app.state.runtime.parentsense)
                self.assertEqual(client.post("/api/mode", json={"mode": "demo"}).status_code, 200)
                self.assertEqual(client.patch("/api/settings", json={"confidence_min": 0.5}).status_code, 200)
                tables = app.state.runtime.store.connection.execute(
                    "SELECT name FROM sqlite_master WHERE name LIKE 'ps_%'").fetchall()
                self.assertEqual(tables, [])


class SwitchCase(ApiCase):
    """A non-dev assignment leaves demo mode through the runtime's mode path, not just the engine."""

    mode = "demo"
    env = {"PARENTSENSE_DEV": "false"}

    def setUp(self) -> None:
        super().setUp()
        self.resync = patch.object(self.runtime.chair, "resync").start()
        self.cancel = patch.object(self.runtime.vision_input, "cancel", new_callable=AsyncMock).start()
        self.stop = patch.object(self.runtime, "stop_vision").start()
        self.sync = patch.object(self.runtime.hardware, "sync_mode", wraps=self.runtime.hardware.sync_mode).start()
        self.addCleanup(patch.stopall)

    def assert_switched(self) -> None:
        self.assertEqual(self.runtime.engine.mode, "hardware")
        self.resync.assert_called_once()
        self.cancel.assert_awaited_once()
        self.stop.assert_called_once()
        self.sync.assert_any_call("hardware")


class DevSwitch(SwitchCase):
    def test_start_forces_hardware_mode_when_not_dev(self) -> None:
        self.assertEqual(self.runtime.engine.mode, "demo")
        self.assertEqual(self.start().status_code, 200)
        self.assert_switched()

    def test_unknown_assignment_does_not_switch(self) -> None:
        self.assertEqual(self.client.post("/api/assignments/nope/start").status_code, 404)
        self.assertEqual(self.runtime.engine.mode, "demo")
        self.resync.assert_not_called()


class AutoStartSwitch(SwitchCase):
    start_time = datetime(2026, 12, 1, 9, 30, tzinfo=UTC).timestamp()  # inside the demo block's window

    def test_auto_start_forces_hardware_mode_when_not_dev(self) -> None:
        self.tick(3)
        self.assertEqual(self.client.get("/api/assignments").json()[0]["state"], "ACTIVE")
        self.assert_switched()


class AutoStartKeepsDemoInDev(ApiCase):
    mode = "demo"
    start_time = datetime(2026, 12, 1, 9, 30, tzinfo=UTC).timestamp()

    def test_auto_start_in_dev_keeps_demo_mode(self) -> None:
        self.tick(3)
        self.assertEqual(self.client.get("/api/assignments").json()[0]["state"], "ACTIVE")
        self.assertEqual(self.runtime.engine.mode, "demo")


class DevAllowsDemo(ApiCase):
    mode = "demo"

    def test_start_keeps_demo_mode_in_dev(self) -> None:
        self.assertEqual(self.start().status_code, 200)
        self.assertEqual(self.runtime.engine.mode, "demo")


class FailingTick(ApiCase):
    def test_a_failing_parentsense_tick_does_not_stop_the_runtime_tick(self) -> None:
        with (
            patch.object(self.ps, "tick", new=AsyncMock(side_effect=RuntimeError("boom"))),
            patch.object(self.runtime.engine, "step", wraps=self.runtime.engine.step) as step,
            patch.object(self.runtime, "process_events", new=AsyncMock()) as events,
            self.assertLogs("focusguard", logging.ERROR),
        ):
            self.now += 1
            self.client.portal.call(self.runtime.tick)
        step.assert_called()
        events.assert_awaited_once()


def utc(second: float) -> datetime:
    return datetime.fromtimestamp(second, UTC)


class Cadence(unittest.IsolatedAsyncioTestCase):
    """``ParentSenseRuntime.tick`` feeds the manager once per new whole second (ruling R35)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        engine = FocusGuardEngine(self.store, mode="hardware", now=1000.0)
        with patch("backend.parentsense.runtime.time.time", return_value=1000.0), patch.dict(os.environ, {"PARENTSENSE_ASSIGNMENTS_FIXTURE": ""}):
            self.ps = ParentSenseRuntime(db_path=Path(tmp.name) / "ps.db", engine=engine, store=self.store,
                                         clock=FixedClock(True), dev=True)
        self.addCleanup(self.ps.close)
        self.fed: list[datetime] = []
        self.ps.manager.tick = MagicMock(side_effect=lambda at, inp: self.fed.append(at) or [])  # type: ignore[method-assign]

    def seconds(self) -> list[float]:
        return [at.timestamp() for at in self.fed]

    async def test_one_tick_per_whole_second(self) -> None:
        for now in (1000.25, 1000.5, 1000.75, 1001.0, 1001.25, 1001.5, 1002.0):
            await self.ps.tick(utc(now))
        self.assertEqual(self.seconds(), [1001.0, 1002.0])

    async def test_a_failure_mid_catch_up_drops_no_second(self) -> None:
        calls = 0

        def flaky(at: datetime, inp: object) -> list[object]:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("boom")
            self.fed.append(at)
            return []

        self.ps.manager.tick = MagicMock(side_effect=flaky)  # type: ignore[method-assign]
        with self.assertRaises(RuntimeError):
            await self.ps.tick(utc(1004.2))
        self.assertEqual(self.seconds(), [1001.0])
        await self.ps.tick(utc(1004.4))
        self.assertEqual(self.seconds(), [1001.0, 1002.0, 1003.0, 1004.0])

    async def test_catch_up_after_a_stall(self) -> None:
        await self.ps.tick(utc(1004.2))
        self.assertEqual(self.seconds(), [1001.0, 1002.0, 1003.0, 1004.0])

    async def test_forward_jump_is_one_tick_and_logged(self) -> None:
        with self.assertLogs("backend.parentsense.runtime", logging.WARNING):
            await self.ps.tick(utc(1000.0 + 3600))
        self.assertEqual(self.seconds(), [4600.0])
        await self.ps.tick(utc(4601.1))
        self.assertEqual(self.seconds(), [4600.0, 4601.0])

    async def test_backward_jump_is_one_tick_with_labels_that_never_go_back(self) -> None:
        await self.ps.tick(utc(1010.0))
        self.fed.clear()
        with self.assertLogs("backend.parentsense.runtime", logging.WARNING):
            await self.ps.tick(utc(500.0))
        self.assertEqual(self.seconds(), [1011.0])
        await self.ps.tick(utc(501.0))
        self.assertEqual(self.seconds(), [1011.0, 1012.0])


if __name__ == "__main__":
    unittest.main()
