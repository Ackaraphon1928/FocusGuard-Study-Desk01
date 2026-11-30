import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from paho.mqtt import client as mqtt

from backend.parentsense.cloud.bridge import CloudBridge
from backend.parentsense.cloud.outbox import Outbox

from test_ps_outbox import envelope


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
