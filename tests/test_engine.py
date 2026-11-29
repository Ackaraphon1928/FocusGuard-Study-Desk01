"""Behavioral checks for the local rules, with no devices, network, or wall clock."""

from copy import deepcopy
import unittest

from backend.engine import AUDIO_SOURCE, CHAIR_MOVEMENT_SOURCE, CHAIR_SOURCE, ENVIRONMENT_SOURCE, VISION_SOURCE, FocusGuardEngine, iso
from backend.storage import Store


OLD_ENVIRONMENT_TOPIC = "focusguard/gateway/environment"


def observed_desk(**changes):
    """A fully observed desk; overrides are sensor fields, not simulator states."""
    telemetry = {
        CHAIR_SOURCE: {"occupied": 1},
        ENVIRONMENT_SOURCE: {"temperature_c": 25, "humidity_percent": 50},
        AUDIO_SOURCE: {"noise_dbfs": -55},
        VISION_SOURCE: {"person_detected": True, "posture": "GOOD", "confidence": .95, "fps": 18, "vision_available": True},
    }
    for key, value in changes.items():
        matches = [payload for payload in telemetry.values() if key in payload]
        if len(matches) != 1:
            raise AssertionError(f"Unknown or ambiguous fixture field: {key}")
        matches[0][key] = value
    return telemetry


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.now = 1_000.0
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=self.now)
        self.engine.patch_settings({
            "posture_warning_seconds": 3,
            "noise_warning_seconds": 3, "warning_cooldown_seconds": 10,
            "occupancy_pause_seconds": 3, "break_duration_seconds": 5,
            "break_interval_minutes": .1, "eye_break_interval_minutes": .1,
            "adaptive_reminders": False,
        }, self.now)

    def tearDown(self):
        self.store.close()

    def observe(self, seconds=1, **changes):
        for _ in range(seconds):
            self.now += 1
            self.engine.step(self.now, observed_desk(**changes))
        return self.engine.state(self.now)

    def events(self, event_type):
        return [e for e in self.store.events(10000) if e["event_type"] == event_type]

    def test_normal_desk_starts_session(self):
        state = self.observe()
        self.assertEqual(state["occupancy"], "USER_PRESENT")
        self.assertEqual(state["session"]["state"], "ACTIVE")
        self.assertEqual(state["score"]["total"], 100)
        self.assertEqual(state["score"]["coverage_percent"], 100)
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.assertFalse(state["actuators"]["buzzer"])

    def test_posture_needs_continuous_evidence_and_resets_after_good_sample(self):
        self.observe(3, posture="SLOUCH")
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.observe(posture="GOOD")
        self.observe(3, posture="SLOUCH")
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        state = self.observe(posture="SLOUCH")
        self.assertEqual(len(self.events("POSTURE_WARNING")), 1)
        self.assertTrue(state["actuators"]["buzzer"])

    def test_warning_cooldown_and_buzzer_pulse_are_bounded(self):
        self.observe(4, posture="SLOUCH")
        self.assertEqual(len(self.events("POSTURE_WARNING")), 1)
        state = self.observe(posture="SLOUCH")
        self.assertFalse(state["actuators"]["buzzer"])
        self.observe(8, posture="SLOUCH")
        self.assertEqual(len(self.events("POSTURE_WARNING")), 1)
        self.observe(posture="SLOUCH")
        self.assertEqual(len(self.events("POSTURE_WARNING")), 2)

    def test_forward_lean_is_a_silent_lean_warning_without_any_distance_rule(self):
        self.engine.patch_settings({"lean_warning_seconds": 3}, self.now)
        state = self.observe(4, posture="LEAN_FORWARD")
        lean_events = self.events("LEAN_WARNING")
        self.assertEqual(len(lean_events), 1)
        self.assertFalse(lean_events[0]["beep"])
        self.assertFalse(state["actuators"]["buzzer"])
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.assertEqual(self.engine.session["slouch_events"], 0)
        self.assertNotIn("distance_cm", self.engine.sensors)
        self.assertNotIn("DISTANCE_WARNING", [rule["id"] for rule in self.engine.state(self.now)["rules"]])

    def test_noise_requires_sustained_level_and_does_not_record_audio(self):
        self.observe(3, noise_dbfs=-15)
        self.assertEqual(self.events("NOISE_WARNING"), [])
        self.observe(noise_dbfs=-15)
        self.assertEqual(len(self.events("NOISE_WARNING")), 1)
        self.assertFalse(self.engine.state(self.now)["privacy"]["audio_recording"])

    def test_absence_pauses_and_returns_without_posture_warning(self):
        self.observe()
        original = self.engine.session["id"]
        away = {"occupied": 0, "person_detected": False, "posture": "SLOUCH"}
        state = self.observe(4, **away)
        self.assertEqual(state["occupancy"], "TEMPORARILY_AWAY")
        self.assertEqual(state["session"]["state"], "PAUSED")
        self.assertFalse(state["actuators"]["buzzer"])
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        paused_seconds = state["session"]["elapsed_seconds"]
        self.observe(5, **away)
        self.assertEqual(self.engine.session["elapsed_seconds"], paused_seconds)
        state = self.observe()
        self.assertEqual(state["session"]["id"], original)
        self.assertEqual(state["session"]["state"], "ACTIVE")

    def test_absence_timeout_ends_and_persists_session(self):
        self.engine.patch_settings({"occupancy_end_minutes": .5}, self.now)
        self.observe()
        session_id = self.engine.session["id"]
        state = self.observe(31, occupied=0, person_detected=False, posture="NO_PERSON")
        self.assertIsNone(state["session"])
        saved = self.store.get_session(session_id)
        self.assertEqual(saved["state"], "ENDED")
        self.assertEqual(saved["end_reason"], "absence_timeout")

    def test_explicit_camera_failure_clears_pose_but_other_sensors_continue(self):
        self.observe(3, posture="SLOUCH")
        state = self.observe(5, posture="SLOUCH", vision_available=False)
        self.assertEqual(state["sensors"]["posture"], "UNKNOWN")
        self.assertIsNone(state["sensors"]["person_detected"])
        self.assertEqual(state["session"]["state"], "ACTIVE")
        self.assertEqual(state["sensors"]["temperature_c"], 25)
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.assertEqual(len(self.events("VISION_OFFLINE")), 1)

    def test_low_confidence_pose_does_not_trigger_posture_alert(self):
        state = self.observe(6, posture="SLOUCH", confidence=.2)
        self.assertEqual(state["sensors"]["posture"], "UNKNOWN")
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.assertIsNone(state["score"]["components"]["posture"])

    def test_stale_camera_cannot_reuse_last_pose(self):
        self.engine.patch_settings({"sensor_stale_seconds": 2}, self.now)
        self.observe(posture="SLOUCH")
        for _ in range(6):
            self.now += 1
            other_sources = observed_desk()
            del other_sources[VISION_SOURCE]
            self.engine.step(self.now, other_sources)
        state = self.engine.state(self.now)
        self.assertEqual(state["health"]["vision"], "offline")
        self.assertEqual(state["sensors"]["posture"], "UNKNOWN")
        self.assertEqual(self.events("POSTURE_WARNING"), [])

    def test_unobserved_gap_does_not_count_as_sustained_bad_posture(self):
        self.observe(posture="SLOUCH")
        # A stalled gateway/scheduler cannot observe the intervening 100 seconds.
        # A new bad sample must begin a new evidence interval.
        self.now += 100
        self.engine.step(self.now, observed_desk(posture="SLOUCH"))
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.observe(3, posture="SLOUCH")
        self.assertEqual(len(self.events("POSTURE_WARNING")), 1)

    def test_missing_sources_do_not_create_perfect_score_or_active_session(self):
        self.engine.step(self.now)
        state = self.engine.state(self.now)
        self.assertIsNone(state["score"]["total"])
        self.assertEqual(state["score"]["coverage_percent"], 0)
        self.assertIsNone(state["session"])
        self.assertTrue(all(d["status"] == "offline" for d in state["devices"]))

    def test_score_is_weighted_explainable_and_declines_for_poor_conditions(self):
        self.observe()
        state = self.observe(posture="SLOUCH")
        self.assertEqual(state["score"]["components"]["posture"], 35)
        self.assertEqual(state["score"]["total"], 77.2)
        self.assertEqual(state["score"]["status"], "FAIR")
        self.assertAlmostEqual(sum(state["score"]["contributions"].values()), state["score"]["total"])
        poor = self.observe(posture="SLOUCH", noise_dbfs=-15, temperature_c=32, humidity_percent=75)
        self.assertEqual(poor["score"]["components"], {"noise": 0, "temperature": 50, "humidity": 50, "posture": 35})
        self.assertEqual(poor["score"]["total"], 29.8)
        self.assertEqual(poor["score"]["status"], "NEEDS ATTENTION")

    def test_partial_snapshot_does_not_keep_omitted_reading_fresh(self):
        self.observe()
        self.now += 1
        self.engine.step(self.now, {ENVIRONMENT_SOURCE: {"humidity_percent": 53}, AUDIO_SOURCE: {"noise_dbfs": -48}})
        state = self.engine.state(self.now)
        self.assertEqual(state["sensors"]["noise_dbfs"], -48)
        self.assertIsNone(state["sensors"]["temperature_c"])
        self.assertIsNone(state["score"]["components"]["temperature"])
        self.assertEqual(state["score"]["components"]["humidity"], 100)
        self.assertEqual(state["score"]["coverage_percent"], 80)

    def test_explicit_vacancy_vetoes_presence_when_other_inputs_disagree(self):
        state = self.observe(4, occupied=0, posture="SLOUCH")
        self.assertEqual(state["sensors"]["posture"], "SLOUCH")
        self.assertIsNone(state["session"])
        self.assertEqual(state["score"]["status"], "EMPTY")
        self.assertIsNone(state["score"]["total"])
        self.assertEqual(state["score"]["coverage_percent"], 0)
        self.assertTrue(all(value is None for value in state["score"]["components"].values()))
        self.assertEqual(self.events("POSTURE_WARNING"), [])
        self.assertEqual(self.store.history()[-1]["occupancy_input"], 0)

    def test_confirmed_occupancy_gets_partial_score_and_missing_noise_is_unavailable(self):
        state = self.observe(person_detected=False, posture="NO_PERSON", confidence=0)
        self.assertIsNotNone(state["session"])
        self.assertEqual(state["sensors"]["posture"], "NO_PERSON")
        self.assertEqual(state["score"]["total"], 100)
        self.assertEqual(state["score"]["coverage_percent"], 65)
        state = self.observe(4, posture="UNKNOWN", noise_dbfs=None)
        self.assertEqual(state["score"]["status"], "UNAVAILABLE")
        self.assertIsNone(state["score"]["total"])
        self.assertIsNone(state["score"]["components"]["noise"])
        self.assertEqual(state["score"]["coverage_percent"], 35)
        # Missing data is never 0 dBFS (loud) or silence.
        self.assertEqual(self.events("NOISE_WARNING"), [])

    def test_missing_chair_occupancy_needs_a_confident_camera_person(self):
        state = self.observe(occupied=None, confidence=.3)
        self.assertEqual(state["occupancy"], "EMPTY")
        self.assertIsNone(state["session"])
        state = self.observe(occupied=None, person_detected=False, posture="NO_PERSON")
        self.assertEqual(state["occupancy"], "EMPTY")

    def test_missing_chair_occupancy_falls_back_to_camera_and_scores(self):
        state = self.observe(occupied=None)
        self.assertEqual(state["occupancy"], "USER_PRESENT")
        self.assertIsNotNone(state["session"])
        self.assertIsNone(state["sensors"]["occupied"])
        self.assertEqual(state["score"]["status"], "GOOD")
        self.assertEqual(state["score"]["total"], 100.0)
        # Advance one more fallback step so dt=1s is accounted into camera_fallback_seconds.
        state = self.observe(occupied=None)
        self.assertGreater(state["session"]["camera_fallback_seconds"], 0.0)

        # Without a confident camera person, occupied=None stays UNAVAILABLE.
        unconfident = self.observe(occupied=None, confidence=.2)
        self.assertEqual(unconfident["score"]["status"], "UNAVAILABLE")
        self.assertIsNone(unconfident["score"]["total"])

    def test_chair_gyro_triad_is_context_and_does_not_change_the_score(self):
        self.engine.patch_settings({"sensor_stale_seconds": 2}, self.now)
        self.observe()
        self.now += 1
        self.engine.step(self.now, {CHAIR_SOURCE: {"occupied": 1}, CHAIR_MOVEMENT_SOURCE: {"gyro_x": 2, "gyro_y": -3, "gyro_z": 4}})
        self.assertEqual(self.engine.sensors["gyro_z"], 4)
        self.assertEqual(self.engine.score["total"], 100)
        self.now += 1
        self.engine.step(self.now, {CHAIR_SOURCE: {"occupied": 1}, CHAIR_MOVEMENT_SOURCE: {"gyro_x": 120}})
        point = self.store.history()[-1]
        self.assertEqual([point[axis] for axis in ("gyro_x", "gyro_y", "gyro_z")], [None, None, None])
        self.assertEqual(point["score_version"], 2)
        self.now += 3
        self.engine.step(self.now)
        self.assertTrue(all(self.engine.sensors[axis] is None for axis in ("gyro_x", "gyro_y", "gyro_z")))

    def test_chair_movement_is_unavailable_unless_the_chair_reports_occupied(self):
        self.observe()
        self.now += 1
        self.engine.step(self.now, {CHAIR_SOURCE: {"occupied": 0}, CHAIR_MOVEMENT_SOURCE: {"gyro_x": 5, "gyro_y": 5, "gyro_z": 5}})
        self.assertTrue(all(self.engine.sensors[axis] is None for axis in ("gyro_x", "gyro_y", "gyro_z")))
        self.assertEqual(self.engine.sensors["occupied"], 0)
        self.assertEqual([d["id"] for d in self.engine.state(self.now)["devices"]].count("chair"), 1)

    def test_internal_source_expiry_replaces_sensor_stale_seconds(self):
        # Chair occupancy is event-driven: valid until its own horizon, not 15 s.
        self.engine.ingest_internal(CHAIR_SOURCE, {"occupied": 1}, self.now, captured=self.now, valid_until=self.now + 1860)
        self.now += 600
        self.engine.step(self.now)
        self.assertEqual(self.engine.sensors["occupied"], 1)
        chair = next(d for d in self.engine.state(self.now)["devices"] if d["id"] == "chair")
        self.assertEqual(chair["status"], "online")
        self.now += 1261
        self.engine.step(self.now)
        self.assertIsNone(self.engine.sensors["occupied"])
        self.engine.ingest_internal(CHAIR_SOURCE, {"occupied": 0}, self.now, captured=self.now, valid_until=self.now + 1860)
        self.engine.clear_internal(CHAIR_SOURCE)
        self.engine.step(self.now)
        self.assertIsNone(self.engine.sensors["occupied"])

    def test_internal_ingest_rejects_topics_and_future_observations(self):
        with self.assertRaises(ValueError):
            self.engine.ingest_internal(OLD_ENVIRONMENT_TOPIC, {"temperature_c": 20}, self.now)
        with self.assertRaises(ValueError):
            self.engine.ingest_internal(CHAIR_SOURCE, {"occupied": 1}, self.now, captured=self.now + 31)
        with self.assertRaises(ValueError):
            self.engine.ingest_internal(CHAIR_SOURCE, {"occupied": 1}, self.now, valid_until=float("nan"))

    def test_ingest_only_accepts_internal_sources(self):
        with self.assertRaises(ValueError):
            self.engine.ingest_internal("focusguard/gateway/environment", {"temperature_c": 20}, self.now)
        self.assertFalse(hasattr(self.engine, "ingest"))

    def test_environment_and_audio_expire_independently(self):
        self.engine.ingest_internal("pi_environment", {"temperature_c": 24, "humidity_percent": 50}, self.now)
        self.engine.ingest_internal("pi_audio", {"noise_dbfs": -45}, self.now + 10)
        self.now += 16
        self.engine.step(self.now)
        self.assertIsNone(self.engine.sensors["temperature_c"])
        self.assertIsNotNone(self.engine.sensors["noise_dbfs"])

    def test_camera_moving_forces_unknown_posture(self):
        self.engine.patch_settings({"posture_warning_seconds": 30}, self.now)
        vision = {"posture": "SLOUCH", "confidence": .9, "person_detected": True, "vision_available": True, "fps": 15, "camera_moving": True}
        for _ in range(32):
            self.now += 1
            self.engine.ingest_internal("vision", vision, self.now)
            self.engine.step(self.now, {CHAIR_SOURCE: {"occupied": 1}})
            self.assertEqual(self.engine.sensors["posture"], "UNKNOWN")
        self.assertEqual(self.engine.session["state"], "ACTIVE")
        self.assertEqual(self.events("POSTURE_WARNING"), [])

    def test_lux_estimate_is_sampled_not_scored(self):
        self.now += 1
        point = self.engine.step(self.now, {**observed_desk(), "vision": {"person_detected": True, "posture": "GOOD", "confidence": .95,
                                                                        "fps": 18, "vision_available": True, "lux_estimate": 320.0}})
        self.assertEqual(point["lux_estimate"], 320.0)
        self.assertNotIn("lux_estimate", self.engine.score["components"])
        self.assertEqual(set(self.engine.score["components"]), {"noise", "temperature", "humidity", "posture"})

    def test_devices_name_the_in_process_sources_without_topics(self):
        self.observe()
        devices = {d["id"]: d for d in self.engine.state(self.now)["devices"]}
        self.assertEqual(set(devices), {"vision", "dht11", "microphone", "chair"})
        self.assertEqual(devices["dht11"]["name"], "Pi DHT11")
        self.assertEqual(devices["microphone"]["name"], "Pi I2S microphone")
        self.assertTrue(all("topic" not in d for d in devices.values()))

    def test_demo_simulator_labels_every_desk_source_simulated(self):
        demo = FocusGuardEngine(Store(":memory:"), mode="demo", now=self.now)
        state = demo.step(self.now + 1) and demo.state(self.now + 1)
        self.assertTrue(all(d["simulated"] for d in state["devices"]))
        self.assertEqual(demo.sensors["lux_estimate"], 320.0)
        self.assertIsNotNone(demo.sensors["noise_dbfs"])

    def test_v1_settings_use_v2_defaults_when_loaded(self):
        self.store.save_settings({"posture_warning_seconds": 12, "distance_min_cm": 30, "noise_threshold": .7, "noise_warning_db": 65,
                                  "light_target_lux": 400, "temperature_fan_c": 28,
                                  "weights": {"lighting": .1, "noise": .1, "thermal": .1, "posture": .2, "distance": .5}})
        restarted = FocusGuardEngine(self.store, mode="hardware", now=self.now)
        self.assertEqual(restarted.settings.posture_warning_seconds, 12)
        # Settings for hardware the desk does not have are dropped, not carried forward.
        for removed in ("distance_min_cm", "noise_threshold", "noise_warning_db", "light_target_lux", "temperature_fan_c"):
            self.assertNotIn(removed, restarted.settings.model_dump())
        self.assertEqual(restarted.settings.noise_warning_dbfs, -20)
        self.assertEqual(restarted.settings.weights.model_dump(), {"noise": .30, "temperature": .20, "humidity": .15, "posture": .35})

    def test_manual_pause_is_not_undone_by_presence_and_time_excludes_pause(self):
        self.observe(5)
        self.engine.control("pause", self.now)
        elapsed = self.engine.session["elapsed_seconds"]
        state = self.observe(10)
        self.assertEqual(state["session"]["state"], "PAUSED")
        self.assertEqual(state["session"]["elapsed_seconds"], elapsed)
        self.engine.control("resume", self.now)
        self.observe(2)
        self.assertEqual(self.engine.session["elapsed_seconds"], elapsed + 2)

    def test_early_break_does_not_reset_continuous_sitting_but_full_break_does(self):
        self.observe(5)
        before = self.engine.session["continuous_sitting_seconds"]
        self.engine.control("break", self.now)
        self.observe(2)
        self.engine.control("finish_break", self.now)
        self.assertEqual(self.engine.session["continuous_sitting_seconds"], before)
        self.engine.control("break", self.now)
        self.observe(5)
        self.engine.control("finish_break", self.now)
        self.assertEqual(self.engine.session["continuous_sitting_seconds"], 0)
        self.assertEqual(self.engine.session["screen_seconds"], 0)
        self.assertEqual(self.engine.session["breaks"], 2)

    def test_sitting_and_screen_reminders_then_break(self):
        self.observe(7)
        self.assertEqual(len(self.events("BREAK_REMINDER")), 1)
        self.assertEqual(len(self.events("EYE_BREAK_REMINDER")), 1)
        self.engine.control("break", self.now)
        state = self.observe(5)
        self.assertFalse(state["actuators"]["buzzer"])
        self.engine.control("finish_break", self.now)
        self.observe(3)
        self.assertEqual(len(self.events("BREAK_REMINDER")), 1)

    def test_end_does_not_immediately_autostart_while_person_stays(self):
        self.observe(3)
        ended = self.engine.control("end", self.now)["session"]
        self.assertEqual(ended["state"], "ENDED")
        self.observe(3)
        self.assertIsNone(self.engine.session)
        self.observe(occupied=0, person_detected=False, posture="NO_PERSON")
        self.observe()
        self.assertIsNotNone(self.engine.session)
        self.assertNotEqual(self.engine.session["id"], ended["id"])

    def test_buzzer_is_the_only_output(self):
        state = self.observe(temperature_c=35)
        self.assertEqual(state["actuators"], {"buzzer": False})
        self.assertFalse(hasattr(self.engine, "set_actuators"))
        self.assertNotIn("lamp_percent", self.store.history()[-1])

    def test_mode_change_ends_session_and_clears_simulator_readings(self):
        self.engine.set_mode("demo", self.now)
        self.observe()
        previous_id = self.engine.session["id"]
        self.now += 1
        state = self.engine.set_mode("hardware", self.now)
        self.assertIsNone(state["session"])
        self.assertIsNone(state["sensors"]["temperature_c"])
        self.assertEqual(state["score"]["coverage_percent"], 0)
        self.assertEqual(self.store.get_session(previous_id)["end_reason"], "mode_changed")

    def test_cloud_boundary_is_aggregate_allowlist_not_session_or_sensor_dump(self):
        self.observe(3)
        session = deepcopy(self.engine.session)
        session.update(frame="secret", audio="speech", user_id="person", samples=[observed_desk()], note="untrusted text")
        aggregates = self.engine.session_aggregates(session)
        allowed = {"session_minutes", "study_condition_score", "good_posture_percent", "slouch_events", "breaks", "noise_warning_minutes", "average_temperature"}
        self.assertEqual(set(aggregates), allowed)
        self.assertEqual(len(aggregates), 7)
        self.assertTrue(all(value is None or isinstance(value, (float, int)) for value in aggregates.values()))
        self.assertFalse(self.engine.state(self.now)["privacy"]["cloud_ai_consent"])

    def test_invalid_telemetry_is_rejected_without_poisoning_fresh_state(self):
        self.observe()
        ENV, AUD, VIS = ENVIRONMENT_SOURCE, AUDIO_SOURCE, VISION_SOURCE
        cases = [
            ("wrong/topic", {"temperature_c": 10}),
            (OLD_ENVIRONMENT_TOPIC, {"temperature_c": 10}),
            ("focusguard/gateway/vision", {"posture": "GOOD"}),
            (ENV, {"temperature_c": float("nan")}),
            (ENV, {"temperature_c": float("inf")}),
            (ENV, {"temperature_c": True}),
            (ENV, {"temperature_c": 90}),
            # dBFS is relative to digital full scale, so it is never positive.
            (AUD, {"noise_dbfs": 3}),
            # The microphone and the DHT11 are separate sources.
            (ENV, {"noise_dbfs": -40}),
            (AUD, {"temperature_c": 20}),
            # Removed hardware: no BH1750, BME280 pressure, analog dB or Node B.
            (ENV, {"lux": 10}),
            (ENV, {"pressure_hpa": 1010}),
            (AUD, {"noise_db": 40}),
            (ENV, {"temperature_c": 20, "sensor_status": {"dht11": True}}),
            ("focusguard/nodeB/environment", {"motion": True}),
            ("focusguard/nodeA/user", {"occupied": 1}),
            ("legacy_distance", {"distance_cm": 60}),
            (ENV, {"distance_cm": 60}),
            (ENV, {"gyro_x": 3}),
            (VIS, {"posture": "FOCUSED"}),
            (VIS, {"posture": "GOOD", "frame": "bytes"}),
            (VIS, {"posture": "GOOD", "lux_estimate": -1}),
            (VIS, {"posture": "GOOD", "tracker_state": "SPINNING"}),
            (VIS, {"posture": "GOOD", "camera_moving": "yes"}),
            (AUD, {"noise_dbfs": -40, "audio": "bytes"}),
            (VIS, {"posture": "GOOD", "timestamp": "2026-10-24T00:00:00"}),
            (ENV, {"temperature_c": 10, "timestamp": iso(self.now + 31)}),
        ]
        for topic, payload in cases:
            with self.subTest(topic=topic, payload=payload):
                with self.assertRaises(ValueError):
                    self.engine.ingest_internal(topic, payload, self.now)
        self.assertEqual(self.engine.sensors["temperature_c"], 25)
        self.assertEqual(self.engine.metrics["invalid_messages"], len(cases))

    def test_vision_diagnostics_are_validated_and_kept_out_of_sensors(self):
        self.observe()
        self.engine.ingest_internal(VISION_SOURCE, {"person_detected": True, "posture": "GOOD", "confidence": .9, "fps": 10, "vision_available": True,
                                                    "camera_moving": False, "tracker_state": "TRACKING", "inference_ms": 20.0, "lux_estimate": 150.0}, self.now)
        self.engine.step(self.now)
        self.assertEqual(self.engine.sensors["lux_estimate"], 150.0)
        self.assertNotIn("camera_moving", self.engine.sensors)
        self.assertNotIn("tracker_state", self.engine.sensors)
        self.assertEqual(self.engine.sources[VISION_SOURCE].diagnostics["tracker_state"], "TRACKING")

    def test_injected_chair_occupancy_is_validated(self):
        self.observe()
        for payload in ({"occupied": True}, {"occupied": 0.0}, {"occupied": 2}, {"distance_cm": 60}):
            with self.subTest(payload=payload):
                self.now += 1
                with self.assertRaises(ValueError):
                    self.engine.step(self.now, {CHAIR_SOURCE: payload})
        self.now += 1
        with self.assertRaises(ValueError):
            self.engine.step(self.now, {"legacy_distance": {"distance_cm": 60}})

    def test_old_captured_reading_cannot_become_fresh_on_receipt(self):
        self.engine.ingest_internal(ENVIRONMENT_SOURCE, {"temperature_c": 22, "timestamp": iso(self.now - 100)}, self.now)
        self.engine.step(self.now)
        self.assertIsNone(self.engine.sensors["temperature_c"])
        self.engine.ingest_internal(ENVIRONMENT_SOURCE, {"temperature_c": 25, "timestamp": iso(self.now)}, self.now)
        with self.assertRaises(ValueError):
            self.engine.ingest_internal(ENVIRONMENT_SOURCE, {"temperature_c": 1, "timestamp": iso(self.now - 1)}, self.now)

    def test_settings_validate_atomically(self):
        original = deepcopy(self.engine.settings)
        for patch in [{"distance_min_cm": 40}, {"distance_warning_seconds": 5}, {"posture_warning_seconds": float("nan")}, {"cloud_ai_consent": "yes"},
                      {"weights": {"posture": 1}}, {"secret": "value"}, {"noise_warning_dbfs": 5},
                      {"light_target_lux": 400}, {"temperature_fan_c": 28}, {"noise_warning_db": 65}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.engine.patch_settings(patch, self.now)
            self.assertEqual(self.engine.settings, original)

    def test_quiet_must_be_below_warning(self):
        with self.assertRaises(ValueError):
            self.engine.patch_settings({"quiet_dbfs": -10}, self.now)
        self.assertEqual(self.engine.settings.quiet_dbfs, -50.0)

    def test_payload_rejects_unknown_bool_and_nan(self):
        cases = [(VISION_SOURCE, {"posture": "GOOD", "frame": "bytes"}),
                 (CHAIR_SOURCE, {"occupied": True}),
                 (CHAIR_SOURCE, {"occupied": 0.0}),
                 (ENVIRONMENT_SOURCE, {"temperature_c": float("nan")})]
        for source, payload in cases:
            with self.subTest(source=source, payload=payload), self.assertRaises(ValueError):
                self.engine.ingest_internal(source, payload, self.now)

    def test_score_uses_quiet_dbfs_setting(self):
        self.engine.patch_settings({"quiet_dbfs": -40}, self.now)
        for noise, expected in ((-40, 100), (-25, 50), (-10, 0)):
            with self.subTest(noise=noise):
                self.now += 1
                state = self.observe(noise_dbfs=noise)
                self.assertEqual(state["score"]["components"]["noise"], expected)

    def test_state_keys_unchanged(self):
        self.assertEqual(set(self.observe()), {
            "actuators", "devices", "events", "health", "mode", "now", "occupancy", "privacy", "rules", "running",
            "scenario", "score", "sensors", "session", "settings", "vision_input", "vision_last_seen", "vision_source"})

    def test_clock_regression_is_rejected_and_restart_closes_unfinished_session(self):
        self.observe(3)
        session_id = self.engine.session["id"]
        with self.assertRaises(ValueError):
            self.engine.step(self.now - 1)
        restarted = FocusGuardEngine(self.store, mode="hardware", now=self.now + 10)
        self.assertIsNone(restarted.session)
        self.assertEqual(self.store.get_session(session_id)["end_reason"], "backend_restart")
        self.assertEqual(restarted.settings.posture_warning_seconds, 3)

    def test_clock_regression_leaves_components_unchanged(self):
        self.observe(4, posture="SLOUCH")
        self.assertTrue(self.engine.rule_engine.condition_since)

        def snapshot():
            metrics = deepcopy(dict(self.engine.metrics))
            metrics.pop("clock_regressions")
            return (deepcopy(self.engine.state(self.now)), deepcopy(self.engine.rule_engine.statuses), metrics,
                    dict(self.engine.rule_engine.condition_since), dict(self.engine.rule_engine.last_warning),
                    self.engine.presence.absent_since, self.engine.buzzer_until,
                    self.engine.sessions.auto_suppressed, self.engine.last_sample,
                    self.engine.observation_valid_until, self.engine.presence.present)

        before = snapshot()
        regressions = self.engine.metrics["clock_regressions"]
        with self.assertRaisesRegex(ValueError, "must not move backwards"):
            self.engine.step(self.engine.last_step - 1)
        self.assertEqual(self.engine.metrics["clock_regressions"], regressions + 1)
        self.assertEqual(snapshot(), before)

    def test_mode_switch_mid_session_resets_every_component(self):
        # Hardware: chair occupancy and a slouch start a session, fire one
        # posture warning (with a buzzer pulse), and keep the debounce running.
        self.observe(4, posture="SLOUCH")
        hardware_session = self.engine.session["id"]
        self.assertEqual(len(self.events("POSTURE_WARNING")), 1)
        self.observe(2, posture="SLOUCH")
        rules = self.engine.rule_engine
        self.assertIn("POSTURE_WARNING", rules.condition_since)
        self.assertIn("POSTURE_WARNING", rules.last_warning)
        pulse_until = self.engine.buzzer_until
        self.assertLess(pulse_until, self.now)  # the pulse has already run out
        self.assertEqual(self.engine.session["state"], "ACTIVE")

        switch = self.now + 1
        state = self.engine.set_mode("demo", switch)

        saved = self.store.get_session(hardware_session)
        self.assertEqual((saved["state"], saved["end_reason"], saved["mode"]), ("ENDED", "mode_changed", "hardware"))
        # set_mode runs one demo step at the switch time: every source now comes
        # from the simulator at that instant, and the hardware slouch is gone.
        self.assertEqual(set(self.engine.sources), {CHAIR_SOURCE, CHAIR_MOVEMENT_SOURCE, ENVIRONMENT_SOURCE, AUDIO_SOURCE, VISION_SOURCE})
        self.assertTrue(all(observation.seen == switch for observation in self.engine.sources.values()))
        vision = next(d for d in state["devices"] if d["id"] == "vision")
        self.assertEqual(vision["last_seen"], iso(switch))
        self.assertEqual(state["sensors"]["posture"], "GOOD")
        self.assertEqual(self.engine.metrics["telemetry_messages"], 5)
        self.assertEqual(self.engine.metrics["clock_regressions"], 0)
        self.assertEqual(self.engine.metrics["warning_counts"], {})
        # Debounces and cooldowns hold no hardware-era entry; the demo step's GOOD
        # posture starts none.
        self.assertEqual(rules.condition_since, {})
        self.assertEqual(rules.last_warning, {})
        # Presence was reset, then re-fused from the simulated chair.
        self.assertTrue(self.engine.present)
        self.assertEqual(self.engine.occupancy, "USER_PRESENT")
        self.assertIsNone(self.engine.presence.absent_since)
        # Not suppressed: the demo step auto-starts a fresh demo session.
        self.assertNotEqual(self.engine.session["id"], hardware_session)
        self.assertEqual((self.engine.session["mode"], self.engine.session["state"]), ("demo", "ACTIVE"))
        # The buzzer flag is off and the pulse is cleared, as on a vision-source change.
        self.assertFalse(state["actuators"]["buzzer"])
        self.assertEqual(self.engine.buzzer_until, 0.0)
        self.assertEqual(len(self.events("SESSION_ENDED")), 1)

    def test_mode_switch_on_a_beeping_tick_turns_the_buzzer_off(self):
        # The fourth slouch tick fires a beeping posture warning; the switch to
        # demo happens on that same tick, while the hardware pulse is still live.
        state = self.observe(4, posture="SLOUCH")
        warnings = self.events("POSTURE_WARNING")
        self.assertEqual(len(warnings), 1)
        self.assertTrue(warnings[0]["beep"])
        self.assertTrue(state["actuators"]["buzzer"])
        self.assertGreater(self.engine.buzzer_until, self.now)

        state = self.engine.set_mode("demo", self.now)

        self.assertEqual((self.engine.session["mode"], self.engine.session["state"]), ("demo", "ACTIVE"))
        self.assertIs(state["actuators"]["buzzer"], False)
        self.assertIs(self.engine.state(self.now)["actuators"]["buzzer"], False)
        self.assertEqual(self.engine.buzzer_until, 0.0)

    def test_away_break_accounting_updates_confirmed_break_seconds_and_breaks(self):
        self.observe(2)
        away = {"occupied": 0, "person_detected": False, "posture": "NO_PERSON"}
        # Short away (< break_duration_seconds=5): pauses as away at absent_for=3, returns at absent_for=4 (<5).
        self.observe(4, **away)
        self.assertEqual(self.engine.session["state"], "PAUSED")
        self.assertEqual(self.engine.session["pause_reason"], "away")
        state = self.observe()
        self.assertEqual(state["session"]["state"], "ACTIVE")
        self.assertEqual(state["session"]["confirmed_break_seconds"], 4.0)
        self.assertEqual(state["session"]["breaks"], 0)

        # Long away (>= break_duration_seconds=5): adds confirmed_break_seconds (6.0) and increments breaks.
        self.observe(6, **away)
        state = self.observe()
        self.assertEqual(state["session"]["confirmed_break_seconds"], 10.0)
        self.assertEqual(state["session"]["breaks"], 1)
        self.assertEqual(state["session"]["continuous_sitting_seconds"], 0.0)

    def test_absence_timeout_snaps_window_end_and_trims_timeout_tail(self):
        self.engine.patch_settings({"occupancy_end_minutes": .5}, self.now)
        self.observe(2)
        session_id = self.engine.session["id"]
        last_present = self.now
        self.assertEqual(self.engine.session["last_present_epoch"], last_present)
        # Empty timeout tail must be trimmed from comparable/disagreement on absence_timeout.
        state = self.observe(31, occupied=0, person_detected=False, posture="NO_PERSON")
        self.assertIsNone(state["session"])
        saved = self.store.get_session(session_id)
        self.assertEqual(saved["end_reason"], "absence_timeout")
        self.assertEqual(saved["window_end"], iso(last_present))
        self.assertEqual(saved["sitting_seconds"], 2.0)
        self.assertEqual(saved["disagreement_seconds"], 0.0)

    def test_micro_session_reportable_flag(self):
        self.observe()
        short_id = self.engine.session["id"]
        for _ in range(2):
            self.now += 10
            self.engine.step(self.now, observed_desk())
        self.engine.control("end", self.now)
        short_saved = self.store.get_session(short_id)
        self.assertEqual(short_saved["sitting_seconds"], 20.0)
        self.assertFalse(short_saved["reportable"])
        self.assertFalse(short_saved["structured_summary"]["reportable"])

        self.observe(occupied=0, person_detected=False, posture="NO_PERSON")
        self.observe()
        long_id = self.engine.session["id"]
        for _ in range(5):
            self.now += 12
            self.engine.step(self.now, observed_desk())
        self.engine.control("end", self.now)
        long_saved = self.store.get_session(long_id)
        self.assertEqual(long_saved["sitting_seconds"], 60.0)
        self.assertTrue(long_saved["reportable"])
        self.assertTrue(long_saved["structured_summary"]["reportable"])

    def test_silent_warm_and_humidity_warnings(self):
        self.engine.patch_settings({"environment_warning_seconds": 3, "warm_warning_c": 30.0}, self.now)
        state = self.observe(4, temperature_c=31.0, humidity_percent=50.0)
        warm_events = self.events("WARM_WARNING")
        self.assertEqual(len(warm_events), 1)
        self.assertFalse(warm_events[0]["beep"])
        self.assertFalse(state["actuators"]["buzzer"])

        state = self.observe(4, temperature_c=25.0, humidity_percent=75.0)
        hum_events = self.events("HUMIDITY_WARNING")
        self.assertEqual(len(hum_events), 1)
        self.assertFalse(hum_events[0]["beep"])
        self.assertFalse(state["actuators"]["buzzer"])

    def test_silent_disagreement_seconds_accumulation(self):
        self.observe()
        before_events = len(self.store.events(1000))
        # Case 1: chair vacant while camera sees confident person (before away pause ends).
        self.observe(2, occupied=0, person_detected=True, posture="GOOD", confidence=.95)
        self.assertGreater(self.engine.session["disagreement_seconds"], 0.0)
        first_disagreement = self.engine.session["disagreement_seconds"]
        # Case 2: chair occupied while camera sees NO_PERSON.
        self.observe(2, occupied=1, person_detected=False, posture="NO_PERSON", confidence=.95)
        self.assertGreater(self.engine.session["disagreement_seconds"], first_disagreement)
        # Zero warning popups emitted for sensor disagreement.
        new_events = self.store.events(1000)
        self.assertEqual(len(new_events), before_events)

    def test_demo_movement_scenario_and_static_break_reminder_context(self):
        demo = FocusGuardEngine(Store(":memory:"), mode="demo", now=self.now)
        demo.patch_settings({
            "break_interval_minutes": .1,
            "eye_break_interval_minutes": 20.0,
            "warning_cooldown_seconds": 5.0,
            "adaptive_reminders": False,
        }, self.now)
        # Normal scenario has low motion (< threshold) -> static-sitting phrasing on break reminder.
        for _ in range(7):
            self.now += 1
            demo.step(self.now)
        normal_breaks = [e for e in demo.store.events(1000) if e["event_type"] == "BREAK_REMINDER"]
        self.assertEqual(len(normal_breaks), 1)
        self.assertIn("sitting still with no chair motion detected", normal_breaks[0]["message"])

        # Switch to movement scenario: elevated accel_* and motion episodes omit static-sitting phrasing.
        demo.control("end", self.now)
        self.now += 5
        demo.set_scenario("movement", self.now)
        demo.control("start", self.now)
        for _ in range(7):
            self.now += 1
            demo.step(self.now)
        state = demo.state(self.now)
        self.assertIsNotNone(state["sensors"]["accel_x"])
        self.assertGreaterEqual(state["sensors"]["accel_dyn_g"], 0.15)
        movement_summary = state["session"]["structured_summary"]["movement"]
        self.assertGreaterEqual(movement_summary["episode_count"], 1)
        self.assertGreater(movement_summary["moving_seconds"], 0.0)
        movement_breaks = [e for e in demo.store.events(1000) if e["event_type"] == "BREAK_REMINDER"]
        self.assertEqual(len(movement_breaks), 2)
        self.assertNotIn("sitting still", movement_breaks[0]["message"])


if __name__ == "__main__":
    unittest.main()
