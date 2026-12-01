"""Server-side history buckets and the events `since` filter."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.storage import Store


def sample(ts: float, **fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "timestamp": "x", "mode": "demo", "occupied": True, "posture": "GOOD", "score": 80.0, "score_coverage_percent": 100.0,
        "temperature_c": 25.0, "humidity_percent": 50.0, "noise_dbfs": -40.0, "gyro_x": 1.0, "gyro_y": 2.0, "gyro_z": 3.0, "fps": 10.0,
    }
    return {**base, **fields}


class StoreBucketTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def add(self, ts: float, mode: str = "demo", **fields: object) -> None:
        self.store.sample(ts, mode, None, sample(ts, mode=mode, **fields))  # type: ignore[arg-type]

    def buckets(self, **kwargs):
        args = {"since": 0.0, "bucket_seconds": 60, "origin": 0.0, "mode": "demo"}
        args.update(kwargs)
        return self.store.history_buckets(**args)

    def test_means_a_max_for_noise_and_counts_per_bucket(self):
        self.add(600, score=80, noise_dbfs=-50, temperature_c=20)
        self.add(601, score=60, noise_dbfs=-20, temperature_c=30)
        self.add(661, score=10, noise_dbfs=-70)
        first, second = self.buckets()
        self.assertEqual(first["start"], 600)
        self.assertEqual(first["samples"], 2)
        self.assertEqual(first["score"], 70)
        self.assertEqual(first["temperature_c"], 25)
        self.assertEqual(first["noise_dbfs_max"], -20)
        self.assertEqual(second["start"], 660)
        self.assertEqual(second["noise_dbfs_max"], -70)

    def test_a_field_without_values_is_null_never_zero(self):
        self.add(600, score=None, humidity_percent=None, noise_dbfs=None, gyro_x=None, fps=None)
        self.add(601, score=None, humidity_percent=None, noise_dbfs=None, gyro_x=None, fps=None)
        row = self.buckets()[0]
        for field in ["score", "humidity_percent", "noise_dbfs_max", "gyro_x", "fps"]:
            self.assertIsNone(row[field], field)
        self.assertEqual(row["temperature_c"], 25)

    def test_records_that_lack_a_field_count_as_missing(self):
        self.store.sample(600, "demo", None, {"timestamp": "x", "mode": "demo", "occupied": True, "posture": "GOOD"})  # type: ignore[arg-type]
        row = self.buckets()[0]
        self.assertEqual(row["samples"], 1)
        self.assertIsNone(row["score"])
        self.assertIsNone(row["noise_dbfs_max"])
        self.assertEqual(row["occupied_share"], 1)

    def test_occupied_share_counts_samples_with_a_known_state_only(self):
        self.add(600, occupied=True)
        self.add(601, occupied=False)
        self.add(602, occupied=False)
        self.add(603, occupied=None)
        row = self.buckets()[0]
        self.assertAlmostEqual(row["occupied_share"], 1 / 3)
        self.assertEqual(row["occupied_seconds"], 1)

    def test_good_posture_share_counts_seated_samples_with_a_known_posture(self):
        self.add(600, posture="GOOD")
        self.add(601, posture="SLOUCH")
        self.add(602, posture="UNKNOWN")
        self.add(603, posture="NO_PERSON")
        self.add(604, posture="GOOD", occupied=False)
        row = self.buckets()[0]
        self.assertEqual(row["posture_samples"], 2)
        self.assertEqual(row["good_posture_share"], 0.5)
        self.add(700, posture="UNKNOWN")
        self.assertIsNone(self.buckets()[-1]["good_posture_share"])

    def test_time_at_the_desk_uses_the_gap_to_the_next_reading_capped_at_five_seconds(self):
        self.add(600, occupied=True)   # 2 s until the next reading
        self.add(602, occupied=False)  # 8 s gap, capped at 5
        self.add(610, occupied=True)   # last reading counts 1 s
        row = self.buckets()[0]
        self.assertEqual(row["covered_seconds"], 2 + 5 + 1)
        self.assertEqual(row["occupied_seconds"], 2 + 1)

    def test_buckets_follow_the_origin_and_stay_in_time_order(self):
        self.add(1000)
        self.add(1299)
        rows = self.buckets(bucket_seconds=300, origin=700.0)
        self.assertEqual([row["start"] for row in rows], [1000])
        rows = self.buckets(bucket_seconds=300, origin=1100.0)
        self.assertEqual([row["start"] for row in rows], [800, 1100])

    def test_since_and_mode_filter_the_samples(self):
        self.add(100)
        self.add(700)
        self.add(700, mode="hardware")
        self.assertEqual([row["start"] for row in self.buckets(since=500.0)], [660])
        self.assertEqual(self.buckets(since=500.0)[0]["samples"], 1)
        self.assertEqual(self.buckets(since=500.0, mode=None)[0]["samples"], 2)

    def test_events_since_keeps_only_newer_events_newest_first(self):
        for index, ts in enumerate([100.0, 200.0, 300.0]):
            self.store.save_event({"id": f"e{index}", "event_type": "X", "timestamp": "t", "mode": "demo", "severity": "info", "message": "m"}, ts)  # type: ignore[typeddict-item]
        self.assertEqual([e["id"] for e in self.store.events(10, since=150.0)], ["e2", "e1"])
        self.assertEqual([e["id"] for e in self.store.events(1, since=150.0)], ["e2"])
        self.assertEqual(len(self.store.events(10)), 3)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"MQTT_ENABLED": "false", "INFLUX_URL": "", "INFLUX_TOKEN": "", "GEMINI_SUMMARY_PROJECT": ""})
        self.env.start()
        self.now = 10_000.0
        self.clock = patch("backend.main.time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.frontend = TemporaryDirectory()
        (Path(self.frontend.name) / "index.html").write_text("<!doctype html><div id='root'></div>", encoding="utf-8")
        self.app = create_app(db_path=":memory:", mode="demo", background=False, frontend_dir=self.frontend.name)
        self.client = TestClient(self.app).__enter__()
        self.store = self.app.state.runtime.store

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.frontend.cleanup()
        self.clock.stop()
        self.env.stop()

    def test_history_buckets_returns_aggregates_for_the_window(self):
        # The app records its own demo samples; these use the hardware mode so they can be told apart.
        self.store.sample(self.now - 100, "hardware", None, sample(0, noise_dbfs=-30))  # type: ignore[arg-type]
        self.store.sample(self.now - 99, "hardware", None, sample(0, noise_dbfs=-10))  # type: ignore[arg-type]
        self.store.sample(self.now - 7200, "hardware", None, sample(0))  # type: ignore[arg-type]
        response = self.client.get("/api/history/buckets", params={"minutes": 60, "bucket_seconds": 60, "mode": "hardware"})
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()
        self.assertEqual(sum(row["samples"] for row in rows), 2)
        self.assertEqual(max(row["noise_dbfs_max"] for row in rows), -10)

    def test_history_buckets_validates_its_parameters(self):
        bad = [
            {"minutes": 60}, {"minutes": 60, "bucket_seconds": 0}, {"minutes": 60, "bucket_seconds": 5},
            {"minutes": 0, "bucket_seconds": 60}, {"minutes": 60, "bucket_seconds": 60, "mode": "x"},
            {"minutes": 60, "bucket_seconds": 60, "origin": "nan"},
            {"minutes": 43200, "bucket_seconds": 60},  # 43,200 buckets: over the cap
        ]
        for params in bad:
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/history/buckets", params=params).status_code, 422)
        self.assertEqual(self.client.get("/api/history/buckets", params={"minutes": 10080, "bucket_seconds": 3600}).status_code, 200)

    def test_events_take_a_since_filter(self):
        for index, offset in enumerate([5000, 300, 10]):
            self.store.save_event({"id": f"e{index}", "event_type": "X", "timestamp": "t", "mode": "demo", "severity": "info", "message": "m"}, self.now - offset)  # type: ignore[typeddict-item]
        def mine(events):
            return [e["id"] for e in events if e["id"].startswith("e")]
        everything = self.client.get("/api/events").json()
        recent = self.client.get("/api/events", params={"since": self.now - 600}).json()
        self.assertEqual(mine(everything), ["e2", "e1", "e0"])
        self.assertEqual(mine(recent), ["e2", "e1"])
        self.assertEqual(recent, everything[:len(recent)])
        self.assertEqual(self.client.get("/api/events", params={"since": "nan"}).status_code, 422)
        self.assertEqual(self.client.get("/api/events", params={"since": -1}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
