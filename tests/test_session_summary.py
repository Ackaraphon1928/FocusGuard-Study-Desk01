"""Unit tests for backend.session_summary: time-weighted metrics, 4-part SCI, and §10 cloud payload."""

import unittest

from backend.models import SensorSnapshot, SessionRecord, Settings, iso
from backend.session_summary import (
    SUMMARY_SCHEMA_VERSION,
    SessionAccumulators,
    build_session_summary,
    filter_reportable_sessions,
    resolve_window_end,
    shared_session_payload,
    summary_from_legacy_record,
)


def make_snapshot(**overrides: object) -> SensorSnapshot:
    base: SensorSnapshot = {
        "person_detected": True,
        "posture": "GOOD",
        "confidence": 0.95,
        "fps": 18.0,
        "vision_available": True,
        "lux_estimate": None,
        "temperature_c": 24.0,
        "humidity_percent": 50.0,
        "noise_dbfs": -55.0,
        "occupied": 1,
        "gyro_x": None,
        "gyro_y": None,
        "gyro_z": None,
        "accel_x": None,
        "accel_y": None,
        "accel_z": None,
        "accel_dyn_g": None,
    }
    base.update(overrides)  # type: ignore[typeddict-item]
    return base


def make_session(**overrides: object) -> SessionRecord:
    base: SessionRecord = {
        "id": "sess-001",
        "started_at": iso(1_000.0),
        "started_epoch": 1_000.0,
        "state": "ENDED",
        "mode": "hardware",
        "vision_source": "hardware_camera",
        "vision_input": "python_backend",
        "elapsed_seconds": 120.0,
        "sitting_seconds": 120.0,
        "continuous_sitting_seconds": 120.0,
        "longest_sitting_seconds": 120.0,
        "screen_seconds": 120.0,
        "breaks": 0,
        "confirmed_break_seconds": 0.0,
        "camera_fallback_seconds": 0.0,
        "disagreement_seconds": 0.0,
        "good_posture_seconds": 120.0,
        "observed_posture_seconds": 120.0,
        "score_integral": 12_000.0,
        "score_seconds": 120.0,
        "good_posture_percent": 100.0,
        "average_score": 100.0,
        "slouch_events": 0,
        "noise_warning_seconds": 0.0,
        "temperature_integral": 2_880.0,
        "temperature_seconds": 120.0,
        "summary": None,
        "pause_reason": None,
        "sample_count": 120,
        "score_version": 2,
        "score_coverage_integral": 12_000.0,
        "average_score_coverage_percent": 100.0,
        "last_present_epoch": 1_120.0,
        "last_present_at": iso(1_120.0),
        "reportable": True,
        "ended_at": iso(1_120.0),
        "end_reason": "user",
    }
    base.update(overrides)  # type: ignore[typeddict-item]
    return base


def feed(
    acc: SessionAccumulators,
    dt: float,
    settings: Settings,
    *,
    state: str = "ACTIVE",
    pause_reason: str | None = None,
    present: bool = True,
    ambiguous_people: bool = False,
    camera_moving: bool = False,
    prev_continuous_sitting: float = 0.0,
    imu_available: bool = True,
    chair_batch_driven: bool = True,
    **sensor_overrides: object,
) -> None:
    acc.account(
        dt,
        state=state,
        pause_reason=pause_reason,
        present=present,
        sensors=make_snapshot(**sensor_overrides),
        settings=settings,
        ambiguous_people=ambiguous_people,
        camera_moving=camera_moving,
        prev_continuous_sitting=prev_continuous_sitting,
        imu_available=imu_available,
        chair_batch_driven=chair_batch_driven,
    )


class SessionSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()

    def test_energy_averaged_noise_dbfs(self) -> None:
        acc = SessionAccumulators()
        feed(acc, 30.0, self.settings, noise_dbfs=-40.0)
        feed(acc, 30.0, self.settings, noise_dbfs=-50.0)
        summary = build_session_summary(make_session(sitting_seconds=60.0), acc, now=1_100.0)
        # 10 * log10((10^-4 + 10^-5) / 2) = -42.596... -> -42.6, not arithmetic -45.0.
        self.assertEqual(summary["environment"]["noise_avg_dbfs"], -42.6)

    def test_noise_spike_hysteresis(self) -> None:
        # Default noise_warning_dbfs = -20.0, hysteresis = 3.0 -> re-arms only at <= -23.0.
        acc_one = SessionAccumulators()
        for level in (-18.0, -21.0, -18.0):
            feed(acc_one, 1.0, self.settings, noise_dbfs=level)
        self.assertEqual(acc_one.noise_spike_count, 1)

        acc_two = SessionAccumulators()
        for level in (-18.0, -24.0, -18.0):
            feed(acc_two, 1.0, self.settings, noise_dbfs=level)
        self.assertEqual(acc_two.noise_spike_count, 2)

    def test_posture_coverage_ratios_entropy_and_unobserved_seconds(self) -> None:
        acc = SessionAccumulators()
        feed(acc, 50.0, self.settings, posture="GOOD")
        feed(acc, 50.0, self.settings, posture="SLOUCH")
        feed(acc, 20.0, self.settings, posture="NO_PERSON", person_detected=False)
        feed(acc, 30.0, self.settings, posture="UNKNOWN", confidence=0.1)

        summary = build_session_summary(make_session(sitting_seconds=150.0), acc, now=1_150.0)
        posture = summary["posture"]
        self.assertEqual(posture["valid_coverage"], round(100.0 / 150.0, 4))
        self.assertEqual(
            posture["ratio"],
            {"GOOD": 0.5, "SLOUCH": 0.5, "LEAN_FORWARD": 0.0, "LEAN_LEFT_RIGHT": 0.0},
        )
        self.assertEqual(posture["posture_entropy"], 1.0)
        self.assertEqual(posture["no_person_seconds"], 20.0)
        self.assertEqual(posture["unknown_seconds"], 30.0)

        # Equal 4-way split produces maximum entropy log2(4) = 2.0.
        acc_four = SessionAccumulators()
        for label in ("GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT"):
            feed(acc_four, 25.0, self.settings, posture=label)
        four_summary = build_session_summary(make_session(sitting_seconds=100.0), acc_four, now=1_100.0)
        self.assertEqual(four_summary["posture"]["posture_entropy"], 2.0)

        # Single posture produces entropy 0.0.
        acc_one = SessionAccumulators()
        feed(acc_one, 60.0, self.settings, posture="GOOD")
        one_summary = build_session_summary(make_session(sitting_seconds=60.0), acc_one, now=1_060.0)
        self.assertEqual(one_summary["posture"]["posture_entropy"], 0.0)

    def test_zero_denominator_nulling_on_empty_session(self) -> None:
        acc = SessionAccumulators()
        session = make_session(
            sitting_seconds=0.0,
            elapsed_seconds=0.0,
            continuous_sitting_seconds=0.0,
            longest_sitting_seconds=0.0,
            reportable=False,
        )
        summary = build_session_summary(session, acc, now=1_000.0)
        self.assertFalse(summary["reportable"])
        self.assertIsNone(summary["environment"]["temperature_avg_c"])
        self.assertIsNone(summary["environment"]["humidity_avg_pct"])
        self.assertIsNone(summary["environment"]["noise_avg_dbfs"])
        self.assertEqual(summary["environment"]["noise_spike_count"], 0)
        self.assertEqual(summary["environment"]["coverage"], {"temperature": None, "humidity": None, "noise": None})

        self.assertIsNone(summary["posture"]["valid_coverage"])
        self.assertEqual(
            summary["posture"]["ratio"],
            {"GOOD": None, "SLOUCH": None, "LEAN_FORWARD": None, "LEAN_LEFT_RIGHT": None},
        )
        self.assertIsNone(summary["posture"]["posture_entropy"])
        self.assertEqual(summary["posture"]["no_person_seconds"], 0.0)
        self.assertEqual(summary["posture"]["unknown_seconds"], 0.0)

        self.assertEqual(summary["movement"]["episode_count"], 0)
        self.assertEqual(summary["movement"]["moving_seconds"], 0.0)
        self.assertIsNone(summary["movement"]["gyro_rms_deg_s"])
        self.assertIsNone(summary["movement"]["accel_dyn_rms_g"])
        self.assertIsNone(summary["movement"]["coverage"])

        self.assertIsNone(summary["quality"]["sensor_disagreement_ratio"])
        self.assertEqual(
            summary["sci"],
            {"environmental": None, "ergonomic": None, "movement_break": None, "routine": None, "total": None},
        )

    def test_movement_summary_with_batch_data_and_imu_loss(self) -> None:
        acc = SessionAccumulators()
        # 60s active sitting with healthy IMU.
        feed(acc, 60.0, self.settings, imu_available=True, chair_batch_driven=True)
        # Episode 1: two batches (3s + 3s = 6s)
        acc.record_chair_motion_batch(started_episode=True, duration_s=3.0, gyro_rms=20.0, accel_dyn_g=0.2)
        acc.record_chair_motion_batch(started_episode=False, duration_s=3.0, gyro_rms=10.0, accel_dyn_g=0.4)
        # 5 lost batches of 3s = 15s lost -> healthy_after_loss = 60 - 15 = 45s -> coverage = 0.75.
        acc.record_movement_loss(5, 3.0)

        summary = build_session_summary(make_session(sitting_seconds=60.0), acc, now=1_060.0)
        mov = summary["movement"]
        self.assertEqual(mov["episode_count"], 1)
        self.assertEqual(mov["moving_seconds"], 6.0)
        # sqrt((400 + 100) / 2) = sqrt(250) = 15.811388... -> 15.81
        self.assertEqual(mov["gyro_rms_deg_s"], 15.81)
        # sqrt((0.04 + 0.16) / 2) = sqrt(0.10) = 0.316227... -> 0.3162
        self.assertEqual(mov["accel_dyn_rms_g"], 0.3162)
        self.assertEqual(mov["coverage"], 0.75)

    def test_movement_summary_heuristic_fallback_path(self) -> None:
        acc = SessionAccumulators()
        feed(acc, 10.0, self.settings, chair_batch_driven=False, gyro_x=18.0, gyro_y=0.0, gyro_z=0.0, accel_dyn_g=0.25)
        feed(acc, 10.0, self.settings, chair_batch_driven=False, gyro_x=18.0, gyro_y=0.0, gyro_z=0.0, accel_dyn_g=0.25)
        feed(acc, 40.0, self.settings, chair_batch_driven=False, gyro_x=1.0, gyro_y=0.0, gyro_z=0.0, accel_dyn_g=0.01)
        summary = build_session_summary(make_session(sitting_seconds=60.0), acc, now=1_060.0)
        self.assertEqual(summary["movement"]["episode_count"], 1)
        self.assertEqual(summary["movement"]["moving_seconds"], 20.0)
        self.assertIsNotNone(summary["movement"]["gyro_rms_deg_s"])
        self.assertIsNotNone(summary["movement"]["accel_dyn_rms_g"])

    def test_quality_disagreement_ratio_and_absence_timeout_trim(self) -> None:
        acc = SessionAccumulators()
        # 40s comparable agreement (occupied=1, GOOD).
        feed(acc, 40.0, self.settings, occupied=1, posture="GOOD", person_detected=True, confidence=0.95)
        # 10s comparable disagreement (occupied=1, NO_PERSON).
        feed(acc, 10.0, self.settings, occupied=1, posture="NO_PERSON", person_detected=False, confidence=0.95)
        # 20s non-comparable (ambiguous_people=True) -> ignored.
        feed(acc, 20.0, self.settings, occupied=0, present=False, ambiguous_people=True, posture="GOOD")
        # 30s empty timeout tail (both chair and camera report empty) -> trimmed by on_absence_timeout().
        feed(acc, 30.0, self.settings, state="PAUSED", pause_reason="away", occupied=0, present=False,
             posture="NO_PERSON", person_detected=False, confidence=0.95)
        self.assertEqual(acc.comparable_presence_seconds, 80.0)
        self.assertEqual(acc.disagreement_seconds, 10.0)

        acc.on_absence_timeout()
        self.assertEqual(acc.comparable_presence_seconds, 50.0)
        self.assertEqual(acc.disagreement_seconds, 10.0)

        summary = build_session_summary(make_session(sitting_seconds=70.0), acc, now=1_100.0)
        self.assertEqual(summary["quality"]["sensor_disagreement_ratio"], 0.2)

    def test_four_part_sci_with_and_without_goal_minutes(self) -> None:
        # 45 min bout limit by default; run 120s with 60s GOOD + 60s SLOUCH -> ergo=50.0
        # temp=24 (100% in band), hum=80 (0% in band), noise=-55 (100% in band) -> env=66.7
        # within_bout=120 / 120 -> movement_break=100.0
        # goal_minutes=4.0 with 120s (2.0 min) -> routine=50.0
        acc = SessionAccumulators()
        feed(acc, 60.0, self.settings, posture="GOOD", temperature_c=24.0, humidity_percent=80.0, noise_dbfs=-55.0)
        feed(acc, 60.0, self.settings, posture="SLOUCH", temperature_c=24.0, humidity_percent=80.0, noise_dbfs=-55.0,
             prev_continuous_sitting=60.0)

        with_goal = build_session_summary(make_session(sitting_seconds=120.0), acc, now=1_120.0, goal_minutes=4.0)
        sci = with_goal["sci"]
        self.assertEqual(sci["environmental"], 66.7)
        self.assertEqual(sci["ergonomic"], 50.0)
        self.assertEqual(sci["movement_break"], 100.0)
        self.assertEqual(sci["routine"], 50.0)
        # 0.30*66.7 + 0.30*50.0 + 0.20*100.0 + 0.20*50.0 = 20.01 + 15.0 + 20.0 + 10.0 = 65.01 -> 65.0
        self.assertEqual(sci["total"], 65.0)

        without_goal = build_session_summary(make_session(sitting_seconds=120.0), acc, now=1_120.0, goal_minutes=None)
        self.assertIsNone(without_goal["sci"]["routine"])
        self.assertIsNone(without_goal["sci"]["total"])

        # Missing ergonomic component (only UNKNOWN posture) nulls total even with goal_minutes.
        acc_no_posture = SessionAccumulators()
        feed(acc_no_posture, 120.0, self.settings, posture="UNKNOWN", confidence=0.1)
        missing_comp = build_session_summary(
            make_session(sitting_seconds=120.0), acc_no_posture, now=1_120.0, goal_minutes=4.0
        )
        self.assertIsNone(missing_comp["sci"]["ergonomic"])
        self.assertIsNone(missing_comp["sci"]["total"])

    def test_shared_session_payload_allowlist_and_micro_session_gate(self) -> None:
        acc = SessionAccumulators()
        feed(acc, 59.0, self.settings)
        short_session = make_session(sitting_seconds=59.0, reportable=False)
        short_session["structured_summary"] = build_session_summary(short_session, acc, now=1_059.0)
        self.assertIsNone(shared_session_payload(short_session, thing_id="desk-01", consent_version=2))

        acc_long = SessionAccumulators()
        feed(acc_long, 60.0, self.settings)
        long_session = make_session(id="abc123", sitting_seconds=60.0, reportable=True)
        long_session["structured_summary"] = build_session_summary(long_session, acc_long, now=1_060.0)
        payload = shared_session_payload(long_session, thing_id="desk-01", consent_version=2, config_version=3)
        assert payload is not None
        expected_keys = {
            "schema_version", "event_id", "thing_id", "session_id", "consent_version",
            "event_type", "window_start", "window_end", "source",
            "occupied_seconds", "camera_fallback_seconds", "confirmed_break_seconds", "longest_sitting_seconds",
            "environment", "posture", "movement", "quality", "sci", "config_version",
        }
        self.assertEqual(set(payload), expected_keys)
        self.assertEqual(payload["schema_version"], SUMMARY_SCHEMA_VERSION)
        self.assertEqual(payload["event_id"], f"desk-01-session-abc123-v{SUMMARY_SCHEMA_VERSION}")
        self.assertEqual(payload["thing_id"], "desk-01")
        self.assertEqual(payload["consent_version"], 2)
        self.assertEqual(payload["config_version"], 3)
        self.assertEqual(payload["event_type"], "session_summary")
        self.assertEqual(payload["source"], "hardware")

    def test_resolve_window_end_filter_and_legacy_fallback(self) -> None:
        timeout_session = make_session(end_reason="absence_timeout", last_present_epoch=1_050.0, ended_at=iso(1_950.0))
        self.assertEqual(resolve_window_end(timeout_session, 2_000.0), iso(1_050.0))

        never_present = make_session(end_reason="absence_timeout", last_present_epoch=None, ended_at=iso(1_950.0))
        self.assertEqual(resolve_window_end(never_present, 2_000.0), iso(1_950.0))

        user_end = make_session(end_reason="user", last_present_epoch=1_050.0, ended_at=iso(1_120.0))
        self.assertEqual(resolve_window_end(user_end, 2_000.0), iso(1_120.0))

        short = make_session(id="s1", sitting_seconds=30.0, reportable=False)
        ok = make_session(id="s2", sitting_seconds=60.0, reportable=True)
        self.assertEqual([s["id"] for s in filter_reportable_sessions([short, ok])], ["s2"])

        legacy_summary = summary_from_legacy_record(ok)
        self.assertEqual(legacy_summary["session_id"], "s2")
        self.assertIsNone(legacy_summary["environment"]["noise_avg_dbfs"])
        self.assertIsNone(legacy_summary["sci"]["total"])


if __name__ == "__main__":
    unittest.main()
