"""Golden characterization run of FocusGuardEngine through its public API only.

The script drives one in-memory engine on an injected 1 s clock through a fixed
sequence of phases and records a normalized snapshot after each one. The result
is pinned in tests/fixtures/engine_golden.json so the engine split can prove it
did not change behaviour.

Regenerate the fixture (only when a behaviour change is intended):

    uv run --project backend --locked python -m tests.engine_golden --write
"""

from collections.abc import Callable
import argparse
import json
import logging
from pathlib import Path
import re

from backend.engine import FocusGuardEngine
from backend.models import AUDIO_SOURCE, CHAIR_MOVEMENT_SOURCE, CHAIR_SOURCE, ENVIRONMENT_SOURCE, VISION_SOURCE, JsonObject
from backend.storage import Store


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "engine_golden.json"
START = 1_000.0
# Shortened debounces keep the run short; every other setting keeps its default.
POSTURE_WARNING_SECONDS = 3.0
NOISE_WARNING_SECONDS = 3.0
COOLDOWN_SECONDS = 60  # the default warning_cooldown_seconds
OCCUPANCY_PAUSE_SECONDS = 15  # the default occupancy_pause_seconds
OCCUPANCY_END_MINUTES = 0.5

# Ids are random, so they are relabelled by shape rather than by key. The
# targets are session ids (uuid4().hex[:12], found in session.id, ended_sessions
# and event session_id) and event ids (the full uuid4().hex). No other string
# in a record is 12 or 32 lowercase hex characters: rule ids are EventType
# names, and timestamps, labels and messages contain other characters.
_ID = re.compile(r"[0-9a-f]{12}|[0-9a-f]{32}")

PC_GOOD_POSE: JsonObject = {"person_detected": True, "posture": "GOOD", "confidence": 0.93, "fps": 15.0,
                            "vision_available": True}


class _Ids:
    """Replace each uuid with a stable first-seen ordinal such as ``session#1``."""

    def __init__(self) -> None:
        self.labels: dict[str, str] = {}
        self.counts: dict[str, int] = {"session": 0, "event": 0}

    def label(self, value: str) -> str:
        if value not in self.labels:
            kind = "session" if len(value) == 12 else "event"
            self.counts[kind] += 1
            self.labels[value] = f"{kind}#{self.counts[kind]}"
        return self.labels[value]

    def normalize(self, value: object) -> object:
        """Relabel every id-shaped string (see ``_ID``) anywhere in a JSON value."""
        if isinstance(value, str):
            return self.label(value) if _ID.fullmatch(value) else value
        if isinstance(value, dict):
            return {key: self.normalize(item) for key, item in value.items()}  # pyright: ignore[reportUnknownVariableType]
        if isinstance(value, (list, tuple)):
            return [self.normalize(item) for item in value]  # pyright: ignore[reportUnknownVariableType]
        return value


class _Run:
    def __init__(self) -> None:
        self.now = START
        self.engine = FocusGuardEngine(Store(":memory:"), mode="demo", now=START)
        self.ids = _Ids()
        self.cursor = 0
        self.samples = 0
        self.records: list[JsonObject] = []

    def tick(self, seconds: int, feed: Callable[[float], None] | None = None) -> None:
        """Advance the clock 1 s at a time; ``feed`` ingests inputs before each step."""
        for _ in range(seconds):
            self.now += 1.0
            if feed is not None:
                feed(self.now)
            if self.engine.step(self.now) is not None:
                self.samples += 1

    def record(self, phase: str) -> None:
        events: list[list[object]] = []
        ended: list[object] = []
        while batch := self.engine.store.events_after(self.cursor):
            for rowid, event in batch:
                self.cursor = rowid
                session_id = event.get("session_id")
                events.append([event["event_type"], event["severity"], event.get("beep"),
                               self.ids.normalize(session_id) if session_id is not None else None])
                if event["event_type"] == "SESSION_ENDED" and session_id is not None:
                    # The persisted aggregate (end_reason, averages) of each ended session.
                    ended.append(self.engine.store.get_session(session_id))
        state: JsonObject = dict(self.engine.state(self.now))
        del state["events"]
        metrics = dict(self.engine.observed_metrics())
        # Ingestion latency measures sender clocks, not engine behaviour, and the
        # telemetry message count depends on how many internal same-now steps the
        # set_*/control methods make, which a refactor may legitimately change.
        # Nothing else is stripped.
        del metrics["ingestion_latency_ms"]
        del metrics["telemetry_messages"]
        record: JsonObject = {"phase": phase, "events": events, "samples": self.samples, "ended_sessions": ended,
                              "warning_counts": metrics["warning_counts"], "metrics": metrics, "state": state}
        normalized = self.ids.normalize(record)
        # Round-trip so the result compares equal to the fixture read by json.load.
        self.records.append(json.loads(json.dumps(normalized, allow_nan=False)))
        self.samples = 0


def _hardware_feed(run: _Run, *, camera_moving: bool) -> Callable[[float], None]:
    engine = run.engine

    def feed(now: float) -> None:
        engine.ingest_internal(ENVIRONMENT_SOURCE, {"temperature_c": 24.5, "humidity_percent": 50.0}, now)
        engine.ingest_internal(AUDIO_SOURCE, {"noise_dbfs": -45.0}, now)
        # Chair occupancy is event-driven and stays valid until the next heartbeat.
        engine.ingest_internal(CHAIR_SOURCE, {"occupied": 1}, now, captured=now, valid_until=now + 900)
        engine.ingest_internal(CHAIR_MOVEMENT_SOURCE, {"gyro_x": 1.5, "gyro_y": -0.5, "gyro_z": 0.25}, now, captured=now)
        engine.ingest_internal(VISION_SOURCE, {"person_detected": True, "posture": "SLOUCH", "confidence": 0.9, "fps": 12.0,
                                               "vision_available": True, "camera_moving": camera_moving,
                                               "tracker_state": "TRACKING" if camera_moving else "CENTERED"}, now)

    return feed


def run_script() -> list[JsonObject]:
    run = _Run()
    engine = run.engine
    engine.patch_settings({"posture_warning_seconds": POSTURE_WARNING_SECONDS,
                           "noise_warning_seconds": NOISE_WARNING_SECONDS}, run.now)

    run.tick(5)
    run.record("01 normal: session auto-starts")

    engine.set_scenario("slouch", run.now)
    # Stop on the tick the warning fires (demo mode beeps too), then one tick
    # later, so both edges of the 1 s buzzer pulse are pinned.
    run.tick(int(POSTURE_WARNING_SECONDS))
    run.record("02a slouch: posture warning fires, buzzer on")

    run.tick(1)
    run.record("02b slouch: the buzzer pulse is over")

    run.tick(COOLDOWN_SECONDS // 2)
    run.record("03 slouch: half the cooldown, second warning suppressed")

    engine.set_scenario("noisy", run.now)
    run.tick(int(NOISE_WARNING_SECONDS) + 2)
    run.record("04 noisy: noise warning fires")

    engine.set_scenario("away", run.now)
    run.tick(OCCUPANCY_PAUSE_SECONDS + 2)
    run.record("05 away: session pauses")

    engine.set_scenario("normal", run.now)
    run.tick(3)
    run.record("06 normal: session resumes")

    engine.patch_settings({"occupancy_end_minutes": OCCUPANCY_END_MINUTES}, run.now)
    engine.set_scenario("away", run.now)
    run.tick(int(OCCUPANCY_END_MINUTES * 60) + 2)
    run.record("06a away: absence timeout ends the session")

    engine.set_scenario("normal", run.now)
    run.tick(3)
    run.record("06b normal: a new session auto-starts")

    engine.control("break", run.now)
    run.tick(10)
    engine.control("finish_break", run.now)
    run.record("07 break: 10 s break, then finish")

    engine.set_scenario("camera_offline", run.now)
    run.tick(3)
    run.record("08a camera offline: vision offline")

    engine.set_scenario("normal", run.now)
    run.tick(2)
    run.record("08b normal: vision online")

    def pc_feed(now: float) -> None:
        engine.ingest_pc_vision(PC_GOOD_POSE, now)

    engine.set_vision_source("pc_camera", run.now)
    run.tick(3, pc_feed)
    run.record("09 pc camera: confident GOOD pose")

    engine.set_vision_source("simulated", run.now)
    run.tick(3)
    run.record("10 simulated vision again")

    engine.set_mode("hardware", run.now)
    run.record("11 set_mode hardware: nothing fed yet")

    # Moving longer than the posture debounce, so a missing camera_moving
    # suppression would show up as a warning here.
    run.tick(int(POSTURE_WARNING_SECONDS) + 2, _hardware_feed(run, camera_moving=True))
    run.record("11a hardware: SLOUCH while the camera moves, no warning")

    # Stop on the tick the warning fires, so the 1 s buzzer pulse is visible.
    still = _hardware_feed(run, camera_moving=False)
    run.tick(int(POSTURE_WARNING_SECONDS) + 1, still)
    run.record("11b hardware: SLOUCH with a still camera, beeping warning")

    # Switch on the firing tick, at the same now, to pin what set_mode does to
    # a buzzer pulse in progress and to the hardware session.
    engine.set_mode("demo", run.now)
    run.record("12a set_mode demo on the firing tick")

    run.tick(2)
    run.record("12b demo mode again")

    engine.control("end", run.now)
    run.record("13 end the session")
    return run.records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="write tests/fixtures/engine_golden.json")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)  # the engine logs every event
    try:
        records = run_script()
    finally:
        logging.disable(logging.NOTSET)
    if args.write:
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(records, indent=1, sort_keys=True) + "\n", encoding="utf8")
        print(f"wrote {len(records)} records to {FIXTURE}")
        return
    for record in records:
        state = record["state"]
        assert isinstance(state, dict)
        session = state["session"]
        session_state = session["state"] if isinstance(session, dict) else None  # pyright: ignore[reportUnknownVariableType]
        print(f"{record['phase']}: session={session_state} occupancy={state['occupancy']} events={record['events']}")


if __name__ == "__main__":
    main()
