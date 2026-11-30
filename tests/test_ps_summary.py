import tempfile
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from backend.events import EventType
from backend.models import EventRecord, SamplePoint, iso
from backend.parentsense.clock import FixedClock
from backend.parentsense.ledger import EvidenceLedger
from backend.parentsense.lifecycle import AssignmentManager
from backend.parentsense.store import AssignmentStore
from backend.parentsense.summary import build_window_summary, conditions_from_store
from backend.parentsense.types import Transition
from backend.storage import Store
from parentsense_contracts.assignment import AssignmentState
from parentsense_contracts.ledger import ConditionsSummary
from tests.test_ps_ledger import make_input
from tests.test_ps_lifecycle import DUE, T0, make

S = AssignmentState
END = T0 + timedelta(seconds=10)
EMPTY = ConditionsSummary(
    temperature_c_avg=None,
    humidity_percent_avg=None,
    noise_dbfs_avg=None,
    posture_good_ratio=None,
    motion_episodes=None,
    posture_warnings=0,
)


def point(at: datetime, **overrides: object) -> SamplePoint:
    base: dict[str, object] = {
        "timestamp": iso(at.timestamp()),
        "mode": "hardware",
        "vision_source": "hardware_camera",
        "vision_input": None,
        "score": None,
        "score_version": 1,
        "score_coverage_percent": 0.0,
        "occupied": True,
        "occupancy_input": None,
        "vision_confidence": 0.9,
        "noise_dbfs": None,
        "temperature_c": None,
        "humidity_percent": None,
        "lux_estimate": None,
        "gyro_x": None,
        "gyro_y": None,
        "gyro_z": None,
        "accel_x": None,
        "accel_y": None,
        "accel_z": None,
        "accel_dyn_g": None,
        "posture": "GOOD",
        "person_detected": True,
        "vision_available": True,
        "fps": None,
        "buzzer": False,
        "session_active": True,
        "session_seconds": 0.0,
    }
    base.update(overrides)
    return base  # pyright: ignore[reportReturnType]


def event(at: datetime, event_type: EventType) -> EventRecord:
    return {
        "id": uuid.uuid4().hex,
        "event_type": event_type.value,
        "severity": "warning",
        "message": "x",
        "timestamp": iso(at.timestamp()),
        "mode": "hardware",
        "vision_source": "hardware_camera",
        "vision_input": None,
    }


class ConditionsFromStore(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "fg.db")
        self.addCleanup(self.store.close)
        self.provider = conditions_from_store(self.store)

    def sample(self, second: int, **overrides: object) -> None:
        at = T0 + timedelta(seconds=second)
        self.store.sample(at.timestamp(), "hardware", None, point(at, **overrides))

    def test_no_samples_is_none_never_zero(self) -> None:
        self.assertEqual(self.provider(T0, END), EMPTY)

    def test_temperature_is_time_weighted(self) -> None:
        for s in range(10):
            self.sample(s, temperature_c=28.0 if s < 5 else 30.0)
        got = self.provider(T0, END)
        self.assertEqual(got.temperature_c_avg, 29.0)
        self.assertIsNone(got.humidity_percent_avg)
        self.assertIsNone(got.noise_dbfs_avg)

    def test_humidity_and_noise_energy_average(self) -> None:
        for s in range(10):
            self.sample(s, humidity_percent=40.0 if s < 5 else 60.0, noise_dbfs=-30.0 if s < 5 else -20.0)
        got = self.provider(T0, END)
        self.assertEqual(got.humidity_percent_avg, 50.0)
        # energy mean of -30 and -20 dBFS is 10*log10((0.001 + 0.01) / 2) = -22.6
        self.assertEqual(got.noise_dbfs_avg, -22.6)

    def test_a_longer_second_weighs_more(self) -> None:
        self.sample(0, temperature_c=20.0)  # holds for 3 s until the next sample
        self.sample(3, temperature_c=30.0)  # holds to the window end: 1 s
        got = self.provider(T0, T0 + timedelta(seconds=4))
        self.assertEqual(got.temperature_c_avg, 22.5)

    def test_a_gap_longer_than_the_cap_does_not_extend_the_reading(self) -> None:
        self.sample(0, temperature_c=20.0)  # counts for 5 s, not the 100 s until the next sample
        self.sample(100, temperature_c=30.0)  # and for 5 s of the 10 s until the window end
        got = self.provider(T0, T0 + timedelta(seconds=110))
        self.assertEqual(got.temperature_c_avg, 25.0)  # uncapped it would be about 20.9

    def test_hitting_the_read_limit_logs_a_warning(self) -> None:
        for s in range(3):
            self.sample(s, temperature_c=28.0)
        with mock.patch("backend.parentsense.summary._HISTORY_LIMIT", 3), self.assertLogs(
            "backend.parentsense.summary", "WARNING"
        ):
            self.provider(T0, END)
        self.store.save_event(event(T0, EventType.POSTURE_WARNING), T0.timestamp())
        with mock.patch("backend.parentsense.summary._EVENT_LIMIT", 1), self.assertLogs(
            "backend.parentsense.summary", "WARNING"
        ):
            self.provider(T0, END)

    def test_only_occupied_samples_count(self) -> None:
        for s in range(10):
            self.sample(s, temperature_c=25.0 if s < 5 else 40.0, occupied=s < 5)
        self.assertEqual(self.provider(T0, END).temperature_c_avg, 25.0)

    def test_samples_outside_the_window_are_ignored(self) -> None:
        self.sample(-5, temperature_c=50.0)
        for s in range(10):
            self.sample(s, temperature_c=28.0)
        self.sample(10, temperature_c=50.0)  # the end is exclusive
        self.sample(11, temperature_c=50.0)
        self.assertEqual(self.provider(T0, END).temperature_c_avg, 28.0)

    def test_posture_good_ratio_counts_only_valid_posture_time(self) -> None:
        postures = ["GOOD"] * 3 + ["SLOUCH"] + ["NO_PERSON", "UNKNOWN"] * 3
        for s, label in enumerate(postures):
            self.sample(s, posture=label)
        got = self.provider(T0, T0 + timedelta(seconds=len(postures)))
        self.assertEqual(got.posture_good_ratio, 0.75)

    def test_no_valid_posture_is_none(self) -> None:
        for s in range(4):
            self.sample(s, posture="UNKNOWN")
        self.assertIsNone(self.provider(T0, T0 + timedelta(seconds=4)).posture_good_ratio)

    def test_motion_episodes_count_gyro_bursts(self) -> None:
        for s in range(10):
            moving = s in {2, 3, 7}  # two episodes
            self.sample(s, occupancy_input=1, gyro_x=40.0 if moving else 1.0, gyro_y=0.0, gyro_z=0.0)
        self.assertEqual(self.provider(T0, END).motion_episodes, 2)

    def test_still_chair_is_zero_but_no_imu_data_is_none(self) -> None:
        for s in range(5):
            self.sample(s, occupancy_input=1, gyro_x=1.0, gyro_y=0.0, gyro_z=0.0)
        self.assertEqual(self.provider(T0, T0 + timedelta(seconds=5)).motion_episodes, 0)
        self.assertIsNone(self.provider(T0 + timedelta(seconds=20), T0 + timedelta(seconds=30)).motion_episodes)

    def test_posture_warnings_are_counted_inside_the_window_only(self) -> None:
        for offset, kind in [
            (-1, EventType.POSTURE_WARNING),
            (0, EventType.POSTURE_WARNING),
            (4, EventType.POSTURE_WARNING),
            (5, EventType.NOISE_WARNING),
            (9, EventType.POSTURE_WARNING),
            (10, EventType.POSTURE_WARNING),
        ]:
            self.store.save_event(event(T0 + timedelta(seconds=offset), kind), (T0 + timedelta(seconds=offset)).timestamp())
        self.assertEqual(self.provider(T0, END).posture_warnings, 3)


class BuildWindowSummary(unittest.TestCase):
    def test_fields_come_from_the_ledger(self) -> None:
        ledger = EvidenceLedger("a1", 2, T0)
        a = make(redo_count=1)
        for s in range(5):
            ledger.add_second(T0 + timedelta(seconds=s), make_input(present=True), S.ACTIVE)
        ledger.record_lock_violation(T0 + timedelta(seconds=2))
        got = build_window_summary(a, ledger, S.FINISHED, END, EMPTY, clock_unsynced=True)
        self.assertEqual(got.assignment_id, "a1")
        self.assertEqual(got.attempt, 2)
        self.assertEqual(got.started_at, T0)
        self.assertEqual(got.ended_at, END)
        self.assertIs(got.end_state, S.FINISHED)
        self.assertEqual(got.totals, ledger.totals())
        self.assertEqual(got.lock_violations, 1)
        self.assertIs(got.clock_unsynced, True)
        self.assertEqual(got.phone_parked_seconds, 0)
        self.assertIsNone(got.handin_id)
        self.assertEqual(got.conditions, EMPTY)

    def test_optional_fields_pass_through(self) -> None:
        ledger = EvidenceLedger("a1", 1, T0)
        got = build_window_summary(
            make(), ledger, S.SUBMITTED, END, EMPTY, clock_unsynced=False, phone_parked_seconds=30, handin_id="h1"
        )
        self.assertEqual((got.phone_parked_seconds, got.handin_id), (30, "h1"))

    def test_an_end_before_the_start_is_clamped(self) -> None:
        ledger = EvidenceLedger("a1", 1, T0)
        got = build_window_summary(make(), ledger, S.FINISHED, T0 - timedelta(seconds=5), EMPTY, clock_unsynced=True)
        self.assertEqual(got.ended_at, T0)


class SummaryOnClose(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = AssignmentStore(Path(tmp.name) / "ps.db")
        self.addCleanup(self.store.close)
        self.windows: list[tuple[datetime, datetime]] = []
        self.provider_result = ConditionsSummary(
            temperature_c_avg=29.0,
            humidity_percent_avg=None,
            noise_dbfs_avg=None,
            posture_good_ratio=0.5,
            motion_episodes=None,
            posture_warnings=2,
        )

        def provider(start: datetime, end: datetime) -> ConditionsSummary:
            self.windows.append((start, end))
            return self.provider_result

        self.clock = FixedClock(True)
        self.manager = AssignmentManager(self.store, self.clock, conditions=provider)
        self.seen: list[Transition] = []
        self.manager.on_transition(self.seen.append)

    def run_block(self, assignment_id: str = "a1") -> None:
        self.store.upsert(make(assignment_id))
        self.manager.start(assignment_id, T0)
        for s in range(1, 6):
            self.manager.tick(T0 + timedelta(seconds=s), make_input(present=True))

    def test_finish_carries_a_summary_matching_the_ledger(self) -> None:
        self.run_block()
        self.manager.finish("a1", T0 + timedelta(seconds=6))
        t = self.seen[-1]
        self.assertIs(t.to_state, S.FINISHED)
        assert t.summary is not None
        ledger = self.manager.ledger("a1")
        assert ledger is not None
        self.assertEqual(t.summary.totals, ledger.totals())
        self.assertEqual(t.summary.attempt, 1)
        self.assertEqual(t.summary.started_at, T0)
        self.assertEqual(t.summary.ended_at, T0 + timedelta(seconds=6))
        self.assertIs(t.summary.end_state, S.FINISHED)
        self.assertEqual(t.summary.conditions, self.provider_result)
        self.assertEqual(self.windows, [(T0, T0 + timedelta(seconds=6))])
        self.assertEqual(self.store.transitions("a1")[-1].summary, t.summary)

    def test_summary_is_there_before_listeners_run_and_is_recorded(self) -> None:
        self.run_block()
        recorded: list[Transition] = []
        self.manager.on_transition(lambda t: recorded.extend(self.store.transitions(t.assignment_id)[-1:]))
        self.manager.finish("a1", T0 + timedelta(seconds=6))
        self.assertIsNotNone(recorded[-1].summary)

    def test_ending_transitions_carry_summaries_and_others_do_not(self) -> None:
        self.run_block()
        self.manager.pause("a1", T0 + timedelta(seconds=6))
        self.assertIsNone(self.seen[-1].summary)
        self.manager.cancel("a1", T0 + timedelta(seconds=7))
        assert self.seen[-1].summary is not None
        self.assertIs(self.seen[-1].summary.end_state, S.CANCELLED)

    def test_never_started_close_has_no_summary(self) -> None:
        self.store.upsert(make("never"))
        self.store.upsert(make("cancelled"))
        out = self.manager.tick(DUE, make_input(present=False))
        self.assertEqual([t.to_state for t in out], [S.OVERDUE, S.OVERDUE])
        self.assertTrue(all(t.summary is None for t in out))
        self.assertEqual(self.windows, [])

    def test_never_started_cancel_has_no_summary(self) -> None:
        self.store.upsert(make("c"))
        self.manager.cancel("c", T0)
        self.assertIsNone(self.seen[-1].summary)

    def test_without_a_provider_the_conditions_are_all_none(self) -> None:
        manager = AssignmentManager(self.store, self.clock)
        self.store.upsert(make("b"))
        manager.start("b", T0)
        manager.finish("b", T0 + timedelta(seconds=3))
        t = self.store.transitions("b")[-1]
        assert t.summary is not None
        self.assertEqual(t.summary.conditions, EMPTY)

    def test_a_failing_provider_does_not_block_the_transition(self) -> None:
        def broken(start: datetime, end: datetime) -> ConditionsSummary:
            raise RuntimeError("store down")

        manager = AssignmentManager(self.store, self.clock, conditions=broken)
        self.store.upsert(make("b"))
        manager.start("b", T0)
        with self.assertLogs("backend.parentsense.lifecycle", "ERROR"):
            manager.finish("b", T0 + timedelta(seconds=3))
        got = self.store.get("b")
        assert got is not None
        self.assertIs(got.state, S.FINISHED)
        t = self.store.transitions("b")[-1]
        assert t.summary is not None
        self.assertEqual(t.summary.conditions, EMPTY)

    def test_redo_attempt_never_started_has_no_stale_summary(self) -> None:
        from parentsense_contracts.shadow import Decision

        self.store.upsert(make("h", kind="homework", handin_methods=["photo"], handin_default="photo"))
        self.manager.start("h", T0)
        self.manager.begin_handin("h", T0 + timedelta(seconds=5))
        self.manager.handin_recorded("h", T0 + timedelta(seconds=6))
        assert self.seen[-1].summary is not None
        self.assertIs(self.seen[-1].summary.end_state, S.SUBMITTED)
        self.manager.apply_decision("h", Decision(action="REDO", due_by=DUE + timedelta(hours=2)), T0 + timedelta(seconds=7))
        self.assertIsNone(self.seen[-1].summary)
        self.manager.cancel("h", T0 + timedelta(seconds=8))
        self.assertIsNone(self.seen[-1].summary)
