"""End-to-end: Smart Chair bridge -> private MQTT 5 broker -> ChairClient -> engine.

Runs only when a local ``mosquitto`` binary exists. Nothing leaves loopback.
"""

import asyncio
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from chair_mqtt import BridgeConfig, BrokerConfig, ChairBridge

from backend.chair import ChairAdapter
from backend.engine import FocusGuardEngine
from backend.storage import Store

BROKER = shutil.which("mosquitto")
NODE, BRIDGE, CONSUMER = "chair-01", "pi-01", "focusguard-test"
MAC = "02:00:00:00:00:01"


def sensor(kind, seq, occupied, **fields):
    value = dict(version=2, type=kind, node_id=NODE, boot_id="0000000000000001", seq=seq, uptime_ms=seq * 100,
                 occupied=occupied, battery_mv=None, config_revision=0, health_flags=0)
    if kind == "STATE_SYNC":
        value["boot_generation"] = "0000000000000001"
    value.update(fields)
    return value


@unittest.skipUnless(BROKER, "private Mosquitto broker unavailable")
class ChairBrokerTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="fg-chair-broker-"))
        self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            self.port = reservation.getsockname()[1]
        config = self.directory / "mosquitto.conf"
        config.write_text(f"listener {self.port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
        log = (self.directory / "broker.log").open("w")
        self.addCleanup(log.close)
        self.broker = subprocess.Popen([BROKER, "-c", str(config)], stdout=log, stderr=log)
        self.addCleanup(self._stop_broker)
        self._wait(lambda: self._port_open(), "broker did not start")

    def _stop_broker(self):
        self.broker.terminate()
        self.broker.wait(timeout=5)

    def _port_open(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=.1):
                return True
        except OSError:
            return False

    @staticmethod
    def _wait(condition, message, timeout=10.0):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() >= end:
                raise AssertionError(message)
            time.sleep(.02)

    async def _until(self, condition, message, timeout=10.0):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() >= end:
                raise AssertionError(message)
            await asyncio.sleep(.02)

    def test_chair_facts_and_movement_reach_the_engine_through_chair_client(self):
        bridge = ChairBridge(
            BridgeConfig(node_id=NODE, sensor_mac=MAC, bridge_id=BRIDGE, consumer_id=CONSUMER,
                         database_path=self.directory / "bridge.sqlite"),
            BrokerConfig(host="127.0.0.1", port=self.port, client_id="smartchair-pi-01", plaintext=True),
        ).start()
        self.addCleanup(bridge.stop)
        self._wait(lambda: bridge.health().subscriptions_ready, "bridge subscriptions not ready")

        store = Store(":memory:")
        self.addCleanup(store.close)
        engine = FocusGuardEngine(store, mode="hardware", now=time.time())
        env = {"CHAIR_ENABLED": "true", "CHAIR_NODE_ID": NODE, "CHAIR_BRIDGE_ID": BRIDGE, "CHAIR_CONSUMER_ID": CONSUMER,
               "CHAIR_MQTT_HOST": "127.0.0.1", "CHAIR_MQTT_PORT": str(self.port), "CHAIR_MQTT_PLAINTEXT": "true",
               "CHAIR_MQTT_CLIENT_ID": "focusguard-test", "CHAIR_DB": str(self.directory / "backend" / "chair.sqlite")}

        async def scenario():
            with patch.dict(os.environ, env, clear=True):
                adapter = ChairAdapter.from_env(engine, lambda point: None)
            await adapter.start()
            try:
                await self._until(lambda: adapter.status == "connected", f"client not ready: {adapter.status}")
                self.assertEqual(bridge.publish(sensor("OCCUPIED", 1, True), source_mac=MAC).status, "accepted")
                await self._until(lambda: engine.sensors["occupied"] == 1, "occupancy did not reach the engine")
                self.assertTrue(engine.present)

                samples = [dict(offset_ms=40 * (i + 1), ax=0, ay=0, az=16384, gx=262, gy=-131, gz=0) for i in range(5)]
                batch = sensor("MOVEMENT_BATCH", 2, True, batch_start_ms=0, duration_ms=3000, end_reason="interval", samples=samples)
                bridge.publish(batch, source_mac=MAC)
                await self._until(lambda: engine.sensors["gyro_x"] == 2.0, "movement did not reach the engine")
                self.assertEqual(engine.sensors["gyro_y"], 1.0)

                bridge.publish(sensor("VACATED", 3, False), source_mac=MAC)
                await self._until(lambda: engine.sensors["occupied"] == 0, "vacancy did not reach the engine")
                self.assertIsNone(engine.sensors["gyro_x"])
                self.assertEqual(adapter.counters["facts"], 3)
                # FocusGuard's durable receipts reach the bridge, so nothing is left to resend.
                await self._until(lambda: bridge.health().pending_publications == 0,
                                  f"receipts missing: {bridge.health()}")
            finally:
                await adapter.stop()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
