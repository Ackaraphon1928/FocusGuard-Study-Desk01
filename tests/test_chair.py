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

from backend.chair import ChairAdapter, ChairSettings, gyro_rms
from backend.engine import FocusGuardEngine
from backend.storage import Store

BOOT_A = "00000000000000a1"
BOOT_B = "00000000000000b2"
MAC = "aa:bb:cc:dd:ee:01"


def telemetry(seq, occupied, boot=BOOT_A):
    return {"node_id": "chair-01", "boot_id": boot, "seq": seq, "uptime_ms": seq * 1000, "occupied": occupied,
            "battery_mv": None, "config_revision": 1, "health_flags": 0}


def seat(seq, kind, occupied, boot=BOOT_A):
    return SeatEvent(version=2, type=kind, **telemetry(seq, occupied, boot))


def event(message, received_ms, generation="0000000000000001"):
    return SensorEvent(schema_version=1, bridge_id="pi-01", publication_id=f"00000000-0000-4000-8000-{message.seq:012d}",
                       source_mac=MAC, received_at_ms=received_ms, boot_generation=generation, message=message)


def movement(seq, gyro, end_reason="interval", occupied=True):
    samples = [MovementSample(offset_ms=40 * (i + 1), ax=0, ay=0, az=16384, gx=gx, gy=gy, gz=gz)
               for i, (gx, gy, gz) in enumerate(gyro)]
    return MovementBatch(**telemetry(seq, occupied), batch_start_ms=0, duration_ms=3000, end_reason=end_reason, samples=samples)


def bridge(status):
    return BridgeStatus(schema_version=1, type="BRIDGE_STATUS", bridge_id="pi-01", instance_id="i-1",
                        status=status, reason=None, observed_at_ms=None)


class FakeClient:
    def __init__(self):
        self.connected = True
        self.ready = True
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
        self.adapter = ChairAdapter(self.engine, self.points.append, self.client, ChairSettings(heartbeat_s=900, movement_batch_s=3))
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


class ChairConfigurationTests(unittest.TestCase):
    def setUp(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        self.engine = FocusGuardEngine(store, mode="hardware", now=time.time())

    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            adapter = ChairAdapter.from_env(self.engine, lambda point: None)
        self.assertIsNone(adapter.client)
        self.assertEqual(adapter.status, "disabled")

    def test_missing_identity_is_reported_without_starting(self):
        with patch.dict(os.environ, {"CHAIR_ENABLED": "true"}, clear=True):
            adapter = ChairAdapter.from_env(self.engine, lambda point: None)
        self.assertEqual(adapter.status, "misconfigured")
        self.assertEqual(adapter.error, "missing CHAIR_NODE_ID")

    def test_plaintext_is_refused_for_a_remote_broker(self):
        with patch.dict(os.environ, {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01",
                                     "CHAIR_MQTT_HOST": "broker.lan", "CHAIR_MQTT_PLAINTEXT": "true"}, clear=True):
            adapter = ChairAdapter.from_env(self.engine, lambda point: None)
        self.assertEqual(adapter.status, "misconfigured")

    def test_valid_configuration_builds_a_real_chair_client(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "nested" / "chair.sqlite3"
            with patch.dict(os.environ, {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": "chair-01", "CHAIR_BRIDGE_ID": "pi-01",
                                         "CHAIR_MQTT_HOST": "127.0.0.1", "CHAIR_MQTT_PORT": "1883", "CHAIR_MQTT_PLAINTEXT": "true",
                                         "CHAIR_DB": str(database)}, clear=True):
                adapter = ChairAdapter.from_env(self.engine, lambda point: None)
            self.assertEqual(type(adapter.client).__name__, "ChairClient")
            self.assertTrue(database.parent.is_dir())
            self.assertEqual(adapter.status, "connecting")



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
