"""Smart Chair adapter: typed chair_mqtt callbacks -> engine, without a broker."""

import asyncio
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from chair_mqtt import (
    BridgeStatus,
    CommandError,
    MovementBatch,
    MovementLoss,
    MovementSample,
    SeatEvent,
    SensorEvent,
    SensorState,
    StateSync,
)

from backend.chair import ChairAdapter, ChairSettings, accel_rms, combined_gyro_rms, gyro_rms
from backend.engine import FocusGuardEngine
from backend.models import CHAIR_SOURCE
from backend.storage import Store

BOOT_A = "00000000000000a1"
BOOT_B = "00000000000000b2"
MAC = "aa:bb:cc:dd:ee:01"


def telemetry(seq, occupied, boot=BOOT_A, health_flags=0):
    return {"node_id": "chair-01", "boot_id": boot, "seq": seq, "uptime_ms": seq * 1000, "occupied": occupied,
            "battery_mv": None, "config_revision": 1, "health_flags": health_flags}


def seat(seq, kind, occupied, boot=BOOT_A, health_flags=0):
    return SeatEvent(version=2, type=kind, **telemetry(seq, occupied, boot, health_flags=health_flags))


def event(message, received_ms, generation="0000000000000001"):
    return SensorEvent(schema_version=1, bridge_id="pi-01", publication_id=f"00000000-0000-4000-8000-{message.seq:012d}",
                       source_mac=MAC, received_at_ms=received_ms, boot_generation=generation, message=message)


def movement(seq, gyro, end_reason="interval", occupied=True, duration_ms=3000, accel=(0, 0, 16384)):
    samples = [MovementSample(offset_ms=40 * (i + 1), ax=accel[0], ay=accel[1], az=accel[2], gx=gx, gy=gy, gz=gz)
               for i, (gx, gy, gz) in enumerate(gyro)]
    return MovementBatch(**telemetry(seq, occupied), batch_start_ms=0, duration_ms=duration_ms,
                         end_reason=end_reason, samples=samples)


def movement_accel(seq, accel_samples, gyro=(0, 0, 0), end_reason="interval", occupied=True, duration_ms=3000):
    samples = [
        MovementSample(offset_ms=40 * (i + 1), ax=ax, ay=ay, az=az, gx=gyro[0], gy=gyro[1], gz=gyro[2])
        for i, (ax, ay, az) in enumerate(accel_samples)
    ]
    return MovementBatch(**telemetry(seq, occupied), batch_start_ms=0, duration_ms=duration_ms,
                         end_reason=end_reason, samples=samples)


def bridge(status):
    return BridgeStatus(schema_version=1, type="BRIDGE_STATUS", bridge_id="pi-01", instance_id="i-1",
                        status=status, reason=None, observed_at_ms=None)


class FakeClient:
    def __init__(self):
        self.connected = True
        self.ready = True
        self.error = None
        self.handlers = {}
        self.started = self.stopped = False

    def _register(self, name):
        def register(callback):
            self.handlers[name] = callback
            return callback
        return register

    def __getattr__(self, name):
        if name.startswith("on_"):
            return self._register(name[3:])
        raise AttributeError(name)

    async def start(self):
        self.started = True
        return self

    async def stop(self):
        self.stopped = True


class ChairAdapterTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.engine = FocusGuardEngine(self.store, mode="hardware", now=time.time())
        self.points = []
        self.client = FakeClient()
        self.engine.add_sample_listener(self.points.append)
        self.adapter = ChairAdapter(self.engine, self.client, ChairSettings(heartbeat_s=900, movement_batch_s=3))
        self.addCleanup(self.store.close)

    def run_async(self, coroutine):
        return asyncio.run(coroutine)

    def test_registers_typed_handlers_on_the_client(self):
        self.assertEqual(set(self.client.handlers),
                         {"event", "state", "movement", "movement_loss", "bridge_status", "command_error"})

    def test_occupancy_event_reaches_the_engine_and_outlives_sensor_stale_seconds(self):
        now_ms = int(time.time() * 1000)
        self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True), now_ms), None))
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.assertTrue(self.engine.present)
        self.assertTrue(self.points)
        # A silent occupied chair stays occupied between heartbeats (2 x 900 + 60 s).
        later = time.time() + 600
        self.engine.step(later)
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.engine.step(later + 1300)
        self.assertIsNone(self.engine.sensors["occupied"])

    def test_late_and_duplicate_facts_never_override_newer_state(self):
        now_ms = int(time.time() * 1000)
        self.run_async(self.adapter.handle_event(event(seat(5, "VACATED", False), now_ms), None))
        self.run_async(self.adapter.handle_event(event(seat(4, "OCCUPIED", True), now_ms - 1000), None))
        self.run_async(self.adapter.handle_event(event(seat(5, "VACATED", False), now_ms), None))
        self.assertEqual(self.engine.sensors["occupied"], 0)
        self.assertEqual(self.adapter.counters["ignored_facts"], 2)
        # A new boot with a higher persistent generation is newer despite a lower seq.
        self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True, BOOT_B), now_ms + 10, "0000000000000002"), None))
        self.assertEqual(self.engine.sensors["occupied"], 1)

    def test_retained_state_restores_occupancy(self):
        message = StateSync(**telemetry(9, True), boot_generation="0000000000000003")
        state = SensorState(schema_version=1, bridge_id="pi-01", publication_id=None, source_mac=MAC,
                            received_at_ms=int(time.time() * 1000), boot_generation="0000000000000003", message=message)
        self.run_async(self.adapter.handle_state(state))
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.assertEqual(self.adapter.snapshot()["last_fact"]["type"], "STATE_SYNC")

    def test_movement_batch_becomes_gyro_rms_in_degrees_per_second(self):
        batch = movement(2, [(131, -262, 0), (-131, 262, 0)])
        self.assertEqual(gyro_rms(batch), {"gyro_x": 1.0, "gyro_y": 2.0, "gyro_z": 0.0})
        self.run_async(self.adapter.handle_movement(batch))
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.assertEqual((self.engine.sensors["gyro_x"], self.engine.sensors["gyro_y"]), (1.0, 2.0))
        # No next batch means the chair stopped moving: movement expires quickly.
        self.engine.step(time.time() + 6)
        self.assertIsNone(self.engine.sensors["gyro_x"])
        self.assertEqual(self.engine.sensors["occupied"], 1)

    def test_empty_final_batch_and_vacancy_clear_movement(self):
        self.run_async(self.adapter.handle_movement(movement(2, [(500, 0, 0)])))
        self.assertIsNotNone(self.engine.sensors["gyro_x"])
        self.run_async(self.adapter.handle_movement(movement(3, [], end_reason="stopped")))
        self.assertIsNone(self.engine.sensors["gyro_x"])
        self.run_async(self.adapter.handle_movement(movement(4, [(500, 0, 0)])))
        self.run_async(self.adapter.handle_event(event(seat(5, "VACATED", False), int(time.time() * 1000)), None))
        self.assertEqual(self.engine.sensors["occupied"], 0)
        self.assertIsNone(self.engine.sensors["gyro_x"])

    def test_bridge_offline_makes_chair_unavailable_and_online_restores_it(self):
        self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True), int(time.time() * 1000)), None))
        self.run_async(self.adapter.handle_bridge_status(bridge("offline")))
        self.assertIsNone(self.engine.sensors["occupied"])
        self.assertEqual(self.adapter.status, "bridge_offline")
        self.run_async(self.adapter.handle_bridge_status(bridge("online")))
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.assertEqual(self.adapter.status, "connected")

    def test_losing_the_broker_clears_chair_data_after_a_grace_period(self):
        self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True), int(time.time() * 1000)), None))
        self.client.connected = False
        now = time.time()
        self.adapter.tick(now)
        self.assertEqual(self.engine.sensors["occupied"], 1)
        self.adapter.tick(now + 31)
        self.assertIsNone(self.engine.sensors["occupied"])
        self.client.connected = True
        self.adapter.tick(now + 32)
        self.assertEqual(self.engine.sensors["occupied"], 1)

    def test_status_becomes_unreachable_after_connect_timeout(self):
        self.client.connected = self.client.ready = False
        self.run_async(self.adapter.start())
        start = time.time()
        self.adapter.tick(start)
        self.assertEqual(self.adapter.snapshot()["connecting_since"], start)
        self.adapter.tick(start + 29)
        self.assertEqual(self.adapter.status, "connecting")
        self.adapter.tick(start + 30)
        self.assertEqual(self.adapter.status, "unreachable")
        # Connecting clears the timer; losing the broker again starts a fresh one.
        self.client.connected = self.client.ready = True
        self.adapter.tick(start + 31)
        self.assertEqual(self.adapter.status, "connected")
        self.assertIsNone(self.adapter.snapshot()["connecting_since"])
        self.client.connected = False
        self.assertEqual(self.adapter.status, "connecting")
        self.adapter.tick(start + 40)
        self.adapter.tick(start + 69)
        self.assertEqual(self.adapter.status, "connecting")
        self.adapter.tick(start + 70)
        self.assertEqual(self.adapter.status, "unreachable")

    def test_connected_but_not_ready_also_times_out(self):
        self.client.ready = False
        start = time.time()
        self.adapter.tick(start)
        self.adapter.tick(start + 30)
        self.assertEqual(self.adapter.status, "unreachable")
        self.adapter.bridge_online = False
        self.assertEqual(self.adapter.status, "bridge_offline")

    def test_snapshot_carries_client_error_and_hint(self):
        adapter = ChairAdapter(self.engine, self.client, hint="check the port")
        snapshot = adapter.snapshot()
        self.assertIsNone(snapshot["error"])
        self.assertEqual(snapshot["hint"], "check the port")
        self.assertIsNone(snapshot["connecting_since"])
        self.client.error = "[SSL: WRONG_VERSION_NUMBER] wrong version number"
        self.assertEqual(adapter.snapshot()["error"], "[SSL: WRONG_VERSION_NUMBER] wrong version number")
        misconfigured = ChairAdapter(self.engine, None, status="misconfigured", error="missing CHAIR_NODE_ID")
        self.assertEqual(misconfigured.snapshot()["error"], "missing CHAIR_NODE_ID")
        self.assertIsNone(misconfigured.snapshot()["hint"])

    def test_snapshot_error_shows_only_a_capped_first_line(self):
        adapter = ChairAdapter(self.engine, self.client)
        self.client.error = "connection refused\nTraceback (most recent call last):\n  File ..."
        self.assertEqual(adapter.snapshot()["error"], "connection refused")
        self.client.error = "x" * 250 + "\nsecond line"
        self.assertEqual(adapter.snapshot()["error"], "x" * 200 + "\u2026")

    def test_demo_mode_keeps_the_simulator_and_hardware_mode_resyncs(self):
        self.engine.set_mode("demo", time.time())
        self.run_async(self.adapter.handle_event(event(seat(1, "VACATED", False), int(time.time() * 1000)), None))
        self.assertEqual(self.engine.sensors["occupied"], 1)  # simulator value
        self.engine.set_mode("hardware", time.time())
        self.assertIsNone(self.engine.sensors["occupied"])
        self.adapter.resync(time.time())
        self.assertEqual(self.engine.sensors["occupied"], 0)

    def test_loss_and_command_errors_are_counted_without_failing(self):
        self.run_async(self.adapter.handle_movement_loss(MovementLoss(**telemetry(3, True), dropped_batches=2)))
        self.run_async(self.adapter.handle_command_error(CommandError(
            schema_version=1, bridge_id="pi-01", error_id="e1", command_id=None, reason="expired", retryable=False, received_at_ms=None)))
        self.assertEqual(self.adapter.counters["movement_batches_lost"], 2)
        self.assertEqual(self.adapter.counters["command_errors"], 1)

    def test_engine_errors_never_escape_the_event_handler(self):
        # Raising would roll back the fact and make the bridge redeliver it forever.
        with patch.object(self.engine, "ingest_internal", side_effect=ValueError("boom")):
            self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True), int(time.time() * 1000)), None))
        self.assertIsNone(self.engine.sensors["occupied"])

    def test_accel_rms_stationary_tilted_and_dynamic_reach_engine_and_history(self):
        self.assertIsNone(accel_rms(movement(1, [], end_reason="stopped")))
        self.assertIsNone(combined_gyro_rms(movement(1, [], end_reason="stopped")))

        for tilted in ((0, 16384, 0), (8192, 8192, 11585)):
            batch = movement_accel(1, [tilted, tilted])
            self.assertEqual(accel_rms(batch), {"accel_x": 0.0, "accel_y": 0.0, "accel_z": 0.0, "accel_dyn_g": 0.0})

        dynamic = movement_accel(2, [(4096, 8192, 16384), (-4096, -8192, 16384)], gyro=(131, 0, 0))
        self.assertEqual(
            accel_rms(dynamic),
            {"accel_x": 0.25, "accel_y": 0.5, "accel_z": 0.0, "accel_dyn_g": 0.1456},
        )
        self.assertEqual(combined_gyro_rms(dynamic), 1.0)
        z_dynamic = movement_accel(3, [(0, 0, 24576), (0, 0, 8192)])
        self.assertEqual(
            accel_rms(z_dynamic),
            {"accel_x": 0.0, "accel_y": 0.0, "accel_z": 0.5, "accel_dyn_g": 0.5},
        )

        self.run_async(self.adapter.handle_movement(dynamic))
        self.assertEqual(self.engine.sensors["accel_x"], 0.25)
        self.assertEqual(self.engine.sensors["accel_y"], 0.5)
        self.assertEqual(self.engine.sensors["accel_z"], 0.0)
        self.assertEqual(self.engine.sensors["accel_dyn_g"], 0.1456)
        # Step 1.5s later (still within movement batch horizon) so a new sample row is recorded.
        self.engine.step(time.time() + 1.5)
        last_point = self.store.history()[-1]
        self.assertEqual(
            (last_point["accel_x"], last_point["accel_y"], last_point["accel_z"], last_point["accel_dyn_g"]),
            (0.25, 0.5, 0.0, 0.1456),
        )

    def test_multi_batch_motion_episode_and_vacant_closure(self):
        self.run_async(self.adapter.handle_movement(movement(1, [(262, 0, 0)], end_reason="interval", duration_ms=3000)))
        self.assertTrue(self.adapter.snapshot()["episode_open"])
        self.run_async(self.adapter.handle_movement(movement(2, [(131, 0, 0)], end_reason="stopped", duration_ms=2000)))
        self.assertFalse(self.adapter.snapshot()["episode_open"])
        assert self.engine.session is not None
        summary = self.engine.session["structured_summary"]
        self.assertEqual(summary["movement"]["episode_count"], 1)
        self.assertEqual(summary["movement"]["moving_seconds"], 5.0)
        self.assertEqual(self.engine.sessions.bout_motion_episodes, 1)

        # Open a new episode, then close it via a vacant movement batch.
        self.run_async(self.adapter.handle_movement(movement(3, [(262, 0, 0)], end_reason="interval", duration_ms=3000)))
        self.assertTrue(self.adapter.snapshot()["episode_open"])
        self.run_async(self.adapter.handle_movement(movement(4, [], end_reason="vacant", occupied=False, duration_ms=0)))
        self.assertFalse(self.adapter.snapshot()["episode_open"])
        self.assertEqual(self.engine.sensors["occupied"], 0)
        self.assertIsNone(self.engine.sensors["gyro_x"])
        self.assertIsNone(self.engine.sensors["accel_x"])
        self.assertIsNone(self.engine.sensors["accel_dyn_g"])

    def test_health_flags_imu_unavailable_and_movement_loss_in_engine(self):
        now_ms = int(time.time() * 1000)
        self.run_async(self.adapter.handle_event(event(seat(1, "OCCUPIED", True, health_flags=1), now_ms), None))
        self.assertIs(self.adapter.snapshot()["imu_available"], False)
        self.assertIs(self.engine.sources[CHAIR_SOURCE].diagnostics["imu_available"], False)
        self.assertTrue(self.engine.present)
        self.assertIsNotNone(self.engine.session)

        self.run_async(self.adapter.handle_movement_loss(MovementLoss(**telemetry(2, True), dropped_batches=2)))
        self.assertEqual(self.adapter.counters["movement_batches_lost"], 2)
        self.assertTrue(self.engine.sessions.bout_movement_lost)
        assert self.engine.sessions._accumulators is not None
        self.assertEqual(self.engine.sessions._accumulators.lost_movement_seconds, 6.0)

        self.run_async(self.adapter.handle_event(event(seat(3, "OCCUPIED", True, health_flags=0), now_ms + 100), None))
        self.assertIs(self.adapter.snapshot()["imu_available"], True)
        self.assertIs(self.engine.sources[CHAIR_SOURCE].diagnostics["imu_available"], True)


class ChairConfigurationTests(unittest.TestCase):
    def setUp(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        self.engine = FocusGuardEngine(store, mode="hardware", now=time.time())

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            adapter = ChairAdapter.from_env(self.engine)
        self.assertIsNone(adapter.client)
        self.assertEqual(adapter.status, "disabled")

    def test_missing_identity_is_reported_without_starting(self):
        with patch.dict(os.environ, {"CHAIR_ENABLED": "true"}, clear=True):
            adapter = ChairAdapter.from_env(self.engine)
        self.assertEqual(adapter.status, "misconfigured")
        self.assertEqual(adapter.error, "missing CHAIR_NODE_ID")

    def test_plaintext_is_refused_for_a_remote_broker(self):
        with patch.dict(os.environ, {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01",
                                     "CHAIR_MQTT_HOST": "broker.lan", "CHAIR_MQTT_PLAINTEXT": "true"}, clear=True):
            adapter = ChairAdapter.from_env(self.engine)
        self.assertEqual(adapter.status, "misconfigured")

    def test_valid_configuration_builds_a_real_chair_client(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "nested" / "chair.sqlite3"
            with patch.dict(os.environ, {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01",
                                         "CHAIR_MQTT_HOST": "127.0.0.1", "CHAIR_MQTT_PORT": "1883", "CHAIR_MQTT_PLAINTEXT": "true",
                                         "CHAIR_DB": str(database)}, clear=True):
                adapter = ChairAdapter.from_env(self.engine)
            self.assertEqual(type(adapter.client).__name__, "ChairClient")
            self.assertTrue(database.parent.is_dir())
            self.assertEqual(adapter.status, "connecting")

    def test_tls_on_plain_port_gets_a_hint(self):
        env = {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01", "CHAIR_MQTT_HOST": "127.0.0.1",
               "CHAIR_MQTT_PORT": "1883", "CHAIR_MQTT_PLAINTEXT": "false", "CHAIR_MQTT_USERNAME": "focus", "CHAIR_MQTT_PASSWORD": "s3cret-pw"}
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {**env, "CHAIR_DB": str(Path(directory) / "chair.sqlite3")}, clear=True), \
                    self.assertLogs("focusguard.chair", "WARNING") as logs:
                adapter = ChairAdapter.from_env(self.engine)
        hint = "Port 1883 is plain MQTT; set CHAIR_MQTT_PLAINTEXT=true for a loopback broker or use the TLS port 8883."
        self.assertEqual(adapter.snapshot()["hint"], hint)
        self.assertEqual(len(logs.output), 1)
        self.assertIn(hint, logs.output[0])
        self.assertNotIn("s3cret-pw", logs.output[0] + str(adapter.snapshot()))

    def test_plaintext_on_tls_port_gets_the_mirror_hint(self):
        env = {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01", "CHAIR_MQTT_HOST": "127.0.0.1",
               "CHAIR_MQTT_PORT": "8883", "CHAIR_MQTT_PLAINTEXT": "true"}
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {**env, "CHAIR_DB": str(Path(directory) / "chair.sqlite3")}, clear=True):
                adapter = ChairAdapter.from_env(self.engine)
        self.assertEqual(adapter.snapshot()["hint"], "Port 8883 is the TLS MQTT port; set CHAIR_MQTT_PLAINTEXT=false or use the plain port 1883 for a loopback broker.")

    def test_matching_port_and_transport_get_no_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01",
                                         "CHAIR_MQTT_HOST": "127.0.0.1", "CHAIR_MQTT_PORT": "1883", "CHAIR_MQTT_PLAINTEXT": "true",
                                         "CHAIR_DB": str(Path(directory) / "chair.sqlite3")}, clear=True):
                adapter = ChairAdapter.from_env(self.engine)
        self.assertIsNone(adapter.snapshot()["hint"])


class ChairApiTests(unittest.TestCase):
    def test_health_and_state_report_the_chair_adapter(self):
        from fastapi.testclient import TestClient

        from backend.main import create_app

        with tempfile.TemporaryDirectory() as frontend, patch.dict(os.environ, {"CHAIR_ENABLED": "false"}):
            app = create_app(db_path=":memory:", mode="hardware", background=False, frontend_dir=frontend)
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/health").json()["chair"], "disabled")
                state = client.get("/api/state").json()
                self.assertEqual(state["chair"]["status"], "disabled")
                self.assertIsNone(state["chair"]["last_fact"])
                # Chair data stays internal: there is no HTTP telemetry route to impersonate it.
                response = client.post("/api/telemetry", json={"topic": "smartchair", "payload": {"occupied": 1}})
                self.assertIn(response.status_code, {404, 405})


if __name__ == "__main__":
    unittest.main()
