"""The window summary: what one assignment attempt looked like, built when it closes (spec §6.5).

``build_window_summary`` joins the evidence ledger with the desk's conditions during the window.
``conditions_from_store`` is the edge's ``ConditionsProvider``: it replays the stored one-second
samples of the window through the backend's ``SessionAccumulators`` so the averages are the same
time-weighted ones a study-session summary reports (temperature and humidity weighted by
duration, noise averaged as energy, GOOD share of valid posture time, motion episodes). Nothing
here reads the clock; the window arrives as aware datetimes. A figure without data is ``None``,
never 0; only ``posture_warnings`` is a count.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import UTC, datetime

from parentsense_contracts.assignment import Assignment, AssignmentState
from parentsense_contracts.ledger import ConditionsSummary, WindowSummary

from ..events import EventType
from ..models import SamplePoint, SensorSnapshot, Settings
from ..session_summary import SessionAccumulators
from ..storage import Store
from .ledger import EvidenceLedger

__all__ = [
    "EMPTY_CONDITIONS",
    "ConditionsProvider",
    "build_window_summary",
    "conditions_from_store",
]

_log = logging.getLogger(__name__)

ConditionsProvider = Callable[[datetime, datetime], ConditionsSummary]

EMPTY_CONDITIONS = ConditionsSummary(
    temperature_c_avg=None,
    humidity_percent_avg=None,
    noise_dbfs_avg=None,
    posture_good_ratio=None,
    motion_episodes=None,
    posture_warnings=0,
)

# The engine samples about once a second. A sample stands for the time until the next one, but
# never for more than this: a longer silence is missing data, not a stretch at the last reading.
MAX_SAMPLE_GAP_S = 5.0
_HISTORY_LIMIT = 200_000  # samples read per window (about 55 hours at one per second)
_EVENT_LIMIT = 100_000


def build_window_summary(
    a: Assignment,
    ledger: EvidenceLedger,
    end_state: AssignmentState,
    ended_at: datetime,
    conditions: ConditionsSummary,
    *,
    clock_unsynced: bool,
    phone_parked_seconds: int = 0,
    handin_id: str | None = None,
) -> WindowSummary:
    """The summary of ``a``'s attempt that the ledger covers. ``ended_at`` is the closing
    transition's time; one before the ledger's start (a clock that stepped back) is clamped to
    it so the window never has negative length."""
    return WindowSummary(
        assignment_id=a.assignment_id,
        attempt=a.attempt,
        started_at=ledger.started_at,
        ended_at=max(ended_at, ledger.started_at),
        end_state=end_state,
        totals=ledger.totals(),
        phone_parked_seconds=phone_parked_seconds,
        conditions=conditions,
        handin_id=handin_id,
        clock_unsynced=clock_unsynced,
        lock_violations=ledger.lock_violations,
    )


def conditions_from_store(store: Store) -> ConditionsProvider:
    """A provider that reads the window ``[start, end)`` from the FocusGuard store."""

    def provider(start: datetime, end: datetime) -> ConditionsSummary:
        samples = _window_samples(store, start, end)
        warnings = _posture_warnings(store, start, end)
        return _conditions(samples, end.timestamp(), warnings)

    return provider


def _epoch(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC).timestamp()


def _window_samples(store: Store, start: datetime, end: datetime) -> list[tuple[float, SamplePoint]]:
    lo, hi = start.timestamp(), end.timestamp()
    stamped = ((_epoch(p["timestamp"]), p) for p in store.history(since=lo, limit=_HISTORY_LIMIT))
    return [(ts, p) for ts, p in stamped if lo <= ts < hi]


def _posture_warnings(store: Store, start: datetime, end: datetime) -> int:
    lo, hi = start.timestamp(), end.timestamp()
    return sum(
        1
        for e in store.events(limit=_EVENT_LIMIT)
        if e["event_type"] == EventType.POSTURE_WARNING.value and lo <= _epoch(e["timestamp"]) < hi
    )


def _snapshot(p: SamplePoint) -> SensorSnapshot:
    return {
        "person_detected": p["person_detected"],
        "posture": p["posture"],
        "confidence": p["vision_confidence"],
        "fps": p["fps"],
        "vision_available": p["vision_available"],
        "lux_estimate": p["lux_estimate"],
        "temperature_c": p["temperature_c"],
        "humidity_percent": p["humidity_percent"],
        "noise_dbfs": p["noise_dbfs"],
        "occupied": p["occupancy_input"],
        "gyro_x": p["gyro_x"],
        "gyro_y": p["gyro_y"],
        "gyro_z": p["gyro_z"],
        "accel_x": p["accel_x"],
        "accel_y": p["accel_y"],
        "accel_z": p["accel_z"],
        "accel_dyn_g": p["accel_dyn_g"],
    }


def _conditions(samples: list[tuple[float, SamplePoint]], end_ts: float, warnings: int) -> ConditionsSummary:
    acc = SessionAccumulators()
    settings = Settings()  # the thresholds only feed in-band tallies this summary does not read
    for i, (ts, p) in enumerate(samples):
        until = samples[i + 1][0] if i + 1 < len(samples) else end_ts
        acc.account(
            min(until - ts, MAX_SAMPLE_GAP_S),
            state="ACTIVE",
            pause_reason=None,
            present=p["occupied"],
            sensors=_snapshot(p),
            settings=settings,
            ambiguous_people=False,
            camera_moving=False,
            prev_continuous_sitting=0.0,
            imu_available=False,
            chair_batch_driven=False,
        )
    noise: float | None = None
    if acc.noise_seconds > 0 and acc.noise_energy_integral > 0:
        noise = round(10.0 * math.log10(acc.noise_energy_integral / acc.noise_seconds), 1)
    valid_posture = sum(acc.posture_seconds.values())
    return ConditionsSummary(
        temperature_c_avg=round(acc.temp_integral / acc.temp_seconds, 1) if acc.temp_seconds > 0 else None,
        humidity_percent_avg=(
            round(acc.humidity_integral / acc.humidity_seconds, 1) if acc.humidity_seconds > 0 else None
        ),
        noise_dbfs_avg=noise,
        posture_good_ratio=round(acc.posture_seconds["GOOD"] / valid_posture, 4) if valid_posture > 0 else None,
        # No gyro reading in the window means motion is unknown, not "no motion".
        motion_episodes=acc.movement_episode_count if acc.gyro_sample_seconds > 0 else None,
        posture_warnings=warnings,
    )
