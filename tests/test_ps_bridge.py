import json
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event
from unittest.mock import patch

from paho.mqtt import client as mqtt

from backend.config import ParentSenseCloudConfig
from backend.parentsense.clock import FixedClock
from backend.parentsense.cloud.bridge import CloudBridge
from backend.parentsense.cloud.outbox import Outbox
from backend.parentsense.cloud.runtime import CloudRuntime
from backend.parentsense.family import FamilyRulesStore
from backend.parentsense.lifecycle import AssignmentManager
from backend.parentsense.store import AssignmentStore
from parentsense_contracts.shadow import SettingsDesired

from tests import test_ps_api as api
from tests.test_ps_ledger import make_input
from tests.test_ps_lifecycle import DUE, T0, homework
from tests.test_ps_outbox import envelope


def wait_for(condition, timeout: float = 5) -> None:
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= end:
            raise AssertionError("condition did not become true")
        time.sleep(0.01)


class FakePublish:
    rc = mqtt.MQTT_ERR_SUCCESS

    def __init__(self, complete: Event):
        self.complete = complete

    def is_published(self) -> bool:
        return self.complete.is_set()


class FakeClient:
    def __init__(self):
        self.ack = Event()
        self.accept = Event()
        self.drop = Event()
        self.entered = Event()
        self.sent: list[str] = []
        self.messages: list[tuple[str, bytes | str]] = []
        self.online = False

    def tls_set(self, **options):
        pass

    def connect(self, host, port, keepalive):
        self.entered.set()
        return mqtt.MQTT_ERR_SUCCESS

    def loop(self, timeout):
        time.sleep(0.005)
        if self.drop.is_set():
            return mqtt.MQTT_ERR_CONN_LOST
        if not self.online and self.accept.is_set():
            self.online = True
            self.on_connect(self, None, None, mqtt.ReasonCode(mqtt.PacketTypes.CONNACK), None)
        return mqtt.MQTT_ERR_SUCCESS

    def subscribe(self, topic, qos):
        return mqtt.MQTT_ERR_SUCCESS, 1

    def publish(self, topic, payload, qos):
        self.sent.append(topic)
        self.messages.append((topic, payload))
        return FakePublish(self.ack)

    def disconnect(self):
        self.online = False
        return mqtt.MQTT_ERR_SUCCESS


class BridgeTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.outbox = Outbox(self.directory / "outbox.sqlite")
        self.addCleanup(self.outbox.close)

    def bridge(self, factory, *, port=8883) -> CloudBridge:
        bridge = CloudBridge(
            endpoint="127.0.0.1", thing_id="desk001", cert_dir=self.directory,
            outbox=self.outbox, client_factory=factory, port=port,
        )
        self.addCleanup(bridge.stop)
        return bridge

    def test_ack_only_after_publish_completion(self) -> None:
        client = FakeClient()
        self.outbox.enqueue("one", envelope(), qos=1)
        bridge = self.bridge(lambda: client)
        self.assertEqual(bridge.status, "off")
        bridge.start()
        wait_for(client.entered.is_set)
        self.assertEqual(bridge.status, "connecting")
        client.accept.set()
        wait_for(lambda: client.sent == ["one"])
        self.assertEqual(bridge.status, "connected")
        self.assertEqual(self.outbox.depth(), 1)
        client.ack.set()
        wait_for(lambda: self.outbox.depth() == 0)

    def test_disconnect_keeps_unacked_rows_and_reconnect_replays(self) -> None:
        first, second = FakeClient(), FakeClient()
        clients = iter((first, second))
        original = envelope()
        self.outbox.enqueue("one", original, qos=1)
        bridge = self.bridge(lambda: next(clients))
        first.accept.set()
        bridge.start()
        wait_for(lambda: first.sent == ["one"])
        first.drop.set()
        wait_for(lambda: bridge.status == "offline")
        self.assertEqual(self.outbox.peek(1)[0].payload_json, original.model_dump_json())
        second.accept.set()
        wait_for(lambda: second.sent == ["one"])
        self.assertEqual(self.outbox.depth(), 1)
        second.ack.set()
        wait_for(lambda: self.outbox.depth() == 0)

    def test_direct_pairing_update_retries_after_disconnect_before_puback(self) -> None:
        first, second = FakeClient(), FakeClient()
        clients = iter((first, second))
        bridge = self.bridge(lambda: next(clients))
        topic = "$aws/things/desk001/shadow/name/settings/update"
        bridge.publish_now(topic, b'{"state":{"reported":{"paired":false}}}', 1)
        first.accept.set()
        bridge.start()
        wait_for(lambda: first.sent == [topic])
        first.drop.set()
        second.accept.set()
        second.ack.set()
        wait_for(lambda: second.sent == [topic])
        self.assertEqual(second.messages, first.messages)

    @unittest.skipUnless(shutil.which("mosquitto"), "private Mosquitto broker unavailable")
    def test_loopback_rows_arrive_in_order(self) -> None:
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        config = self.directory / "mosquitto.conf"
        config.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
        broker = subprocess.Popen(
            [shutil.which("mosquitto"), "-c", str(config)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        def stop_broker() -> None:
            broker.terminate()
            broker.wait(timeout=5)

        self.addCleanup(stop_broker)

        def available() -> bool:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    return True
            except OSError:
                return False

        wait_for(available)
        subscriber = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="wp07-subscriber")
        subscribed = Event()
        received: list[str] = []
        subscriber.on_subscribe = lambda *_: subscribed.set()
        subscriber.on_message = lambda _c, _u, message: received.append(message.topic)
        subscriber.connect("127.0.0.1", port)
        subscriber.subscribe("wp07/#", qos=1)
        subscriber.loop_start()

        def stop_subscriber() -> None:
            subscriber.disconnect()
            subscriber.loop_stop()

        self.addCleanup(stop_subscriber)
        wait_for(subscribed.is_set)
        local = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="desk001")
        topics = ["wp07/one", "wp07/two", "wp07/three"]
        for topic in topics:
            self.outbox.enqueue(topic, envelope(), qos=1)
        with patch.object(local, "tls_set"):
            self.bridge(lambda: local, port=port).start()
            wait_for(lambda: len(received) == 3 and self.outbox.depth() == 0)
        self.assertEqual(received, topics)


class CloudRuntimeTest(api.ApiCase):
    env = {
        "PARENTSENSE_CLOUD_ENABLED": "true",
        "PARENTSENSE_THING_NAME": "desk001",
        "PARENTSENSE_IOT_ENDPOINT": "127.0.0.1",
    }
    mode = "demo"

    def setUp(self) -> None:
        self.mqtt = FakeClient()
        self.mqtt.accept.set()
        self.mqtt.ack.set()
        self.client_factory = self.enterContext(patch(
            "backend.parentsense.cloud.bridge.mqtt.Client", return_value=self.mqtt,
        ))
        super().setUp()

    def pairing_reports(self):
        return [
            json.loads(payload)["state"]["reported"]["pairing"]
            for topic, payload in self.mqtt.messages if topic.endswith("/settings/update")
        ]

    def test_pairing_requires_pin_caches_rotates_and_reports_only_hash(self) -> None:
        self.assertIsNone(self.client.get("/api/pairing").json()["code"])
        self.assertEqual(self.pairing_reports(), [])
        self.assertEqual(self.client.post("/api/admin/pin", json={"pin": "123456"}).status_code, 204)
        response = self.client.get("/api/pairing")
        first = response.json()
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertRegex(first["code"], r"^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}-[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{4}$")
        self.assertEqual(datetime.fromisoformat(first["expires_at"]).timestamp(), self.now + 600)
        wait_for(lambda: len(self.pairing_reports()) == 1)
        normalized = first["code"].replace("-", "")
        self.assertEqual(self.pairing_reports()[0], {
            "code_hash": sha256(normalized.encode()).hexdigest(), "expires_at": first["expires_at"],
        })
        self.assertEqual(self.client.get("/api/pairing").json(), first)
        rotated = self.client.get("/api/pairing", headers={"X-ParentSense-New-Code": "true"}).json()
        self.assertNotEqual(first["code"], rotated["code"])
        wait_for(lambda: len(self.pairing_reports()) == 2)
        self.now += 600
        self.assertNotEqual(self.client.get("/api/pairing").json()["code"], rotated["code"])

    def test_paired_view_has_null_names_and_no_code(self) -> None:
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.ps.cloud.shadows.apply_settings(
            SettingsDesired(config_version=1, household_id="hh1", student_id="s1"), self.ps.now(),
        )
        self.assertEqual(self.client.get("/api/pairing").json(), {
            "paired": True, "pin_set": True, "code": None, "expires_at": None,
            "household_name": None, "student_name": None,
        })
        self.assertEqual(self.pairing_reports(), [])

    def test_lifespan_connects_publishes_tick_and_transitions_then_stops(self) -> None:
        bridge = self.ps.cloud.bridge
        wait_for(lambda: bridge.status == "connected")
        self.assertEqual(self.start().status_code, 200)
        self.tick()
        wait_for(lambda: any(topic.endswith("/environment") for topic in self.mqtt.sent))
        wait_for(lambda: any(topic.endswith("/assignment") for topic in self.mqtt.sent))
        self.assertTrue(any(topic.endswith("/health") for topic in self.mqtt.sent))
        transition = next(json.loads(payload) for topic, payload in self.mqtt.messages if topic.endswith("/assignment"))
        self.assertEqual((transition["state"], transition["source"]), ("ACTIVE", "simulator"))
        self.assertTrue(transition["clock_synced"])
        self.client.__exit__(None, None, None)
        self.assertEqual(bridge.status, "off")


class CloudDisabledTest(api.ApiCase):
    env = {"PARENTSENSE_CLOUD_ENABLED": "false"}

    def test_without_bridge_pin_does_not_generate_or_enqueue_pairing(self) -> None:
        self.assertIsNone(self.ps.cloud)
        self.client.post("/api/admin/pin", json={"pin": "123456"})
        self.assertIsNone(self.client.get("/api/pairing").json()["code"])
        self.assertEqual(self.start().status_code, 200)
        self.tick()


class CloudReplayTest(unittest.TestCase):
    def test_restart_replays_missed_transitions_once_with_both_window_summaries(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "desk.sqlite"
            store = AssignmentStore(path, now=lambda: T0)
            self.addCleanup(store.close)
            manager = AssignmentManager(store, FixedClock(True))
            store.save(homework(allow_late=True))
            manager.start("a1", T0)
            manager.tick(DUE, make_input())
            manager.begin_handin("a1", DUE + timedelta(seconds=1))
            manager.handin_recorded("a1", DUE + timedelta(seconds=2))

            for expected_count in (4, 0):
                client = FakeClient()
                client.accept.set()
                client.ack.set()
                with patch("backend.parentsense.cloud.bridge.mqtt.Client", return_value=client):
                    cloud = CloudRuntime(
                        ParentSenseCloudConfig("desk001", "127.0.0.1", Path(folder)), path,
                        AssignmentManager(store, FixedClock(True)), FamilyRulesStore(store),
                        now=lambda: T0, source=lambda: "hardware", dev=False,
                    )
                    cloud.start()
                    try:
                        wait_for(lambda: any(t.endswith("/assignments/get") for t in client.sent))
                        wait_for(lambda: cloud.outbox.transition_cursor("a1") == 4 and cloud.outbox.depth() == 0)
                    finally:
                        cloud.close()
                rows = [json.loads(raw) for t, raw in client.messages if t.endswith("/assignment")]
                self.assertEqual(len(rows), expected_count)
                if expected_count:
                    self.assertEqual(datetime.fromisoformat(rows[0]["ts"]), T0)
                    summaries = [row["summary"] for row in rows if row["summary"] is not None]
                    self.assertEqual([(s["attempt"], s["end_state"]) for s in summaries], [
                        (1, "OVERDUE"), (1, "SUBMITTED"),
                    ])
