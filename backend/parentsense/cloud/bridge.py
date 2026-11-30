"""One MQTT/TLS connection for ParentSense, owned by a background thread."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock, Thread
from typing import Literal

from paho.mqtt import client as mqtt
from paho.mqtt.enums import CallbackAPIVersion
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from .outbox import Outbox

MqttClient = mqtt.Client
Status = Literal["off", "connecting", "connected", "offline"]
MessageHandler = Callable[[str, bytes], None]
_BATCH_SIZE = 20

_log = logging.getLogger(__name__)


class CloudBridge:
    def __init__(
        self, *, endpoint: str, thing_id: str, cert_dir: Path, outbox: Outbox,
        client_factory: Callable[[], MqttClient] | None = None, port: int = 8883,
    ) -> None:
        self._endpoint = endpoint
        self._port = port
        self._cert_dir = cert_dir
        self._outbox = outbox
        self._factory = client_factory or (
            lambda: mqtt.Client(CallbackAPIVersion.VERSION2, client_id=thing_id)
        )
        self._stop = Event()
        self._thread: Thread | None = None
        self._status: Status = "off"
        self._lock = Lock()
        self._subscriptions: dict[str, MessageHandler] = {}
        self._connect_handlers: list[Callable[[], None]] = []
        self._direct: SimpleQueue[tuple[str, bytes, int]] = SimpleQueue()
        self._direct_pending: tuple[str, bytes, int] | None = None

    @property
    def status(self) -> Status:
        return self._status

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._status = "connecting"
            self._thread = Thread(target=self._run, name="parentsense-mqtt", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            self._thread = None
        self._status = "off"

    def subscribe(self, topic: str, handler: MessageHandler) -> None:
        with self._lock:
            self._subscriptions[topic] = handler

    def on_connect(self, handler: Callable[[], None]) -> None:
        with self._lock:
            self._connect_handlers.append(handler)

    def publish_now(self, topic: str, payload: bytes, qos: int) -> None:
        self._direct.put((topic, payload, qos))

    def _connected(
        self, client: MqttClient, userdata: object, flags: mqtt.ConnectFlags, reason: ReasonCode,
        properties: Properties | None,
    ) -> None:
        self._status = "offline" if reason.is_failure else "connected"
        if reason.is_failure:
            _log.warning("ParentSense MQTT connection refused: %s", reason)

    def _message(self, client: MqttClient, userdata: object, message: mqtt.MQTTMessage) -> None:
        with self._lock:
            handler = self._subscriptions.get(message.topic)
        if handler is not None:
            try:
                handler(message.topic, bytes(message.payload))
            except Exception:
                _log.exception("ParentSense MQTT message handler failed")

    def _run(self) -> None:
        delay = 1
        while not self._stop.is_set():
            self._status = "connecting"
            client = self._factory()
            try:
                client.tls_set(  # pyright: ignore[reportUnknownMemberType] -- Paho's cert_reqs annotation
                    ca_certs=str(self._cert_dir / "AmazonRootCA1.pem"),
                    certfile=str(self._cert_dir / "certificate.pem.crt"),
                    keyfile=str(self._cert_dir / "private.pem.key"),
                )
                client.on_connect = self._connected
                client.on_message = self._message
                if client.connect(self._endpoint, self._port, keepalive=30) == mqtt.MQTT_ERR_SUCCESS:
                    self._serve(client)
            except (OSError, ValueError) as exc:
                _log.warning("ParentSense MQTT connection failed: %s", exc)
            except Exception:
                _log.exception("ParentSense MQTT worker failed")
            finally:
                if self.status == "connected":
                    delay = 1
                self._status = "offline"
                client.disconnect()
            self._stop.wait(delay)
            delay = min(delay * 2, 60)

    def _serve(self, client: MqttClient) -> None:
        subscriptions: set[str] = set()
        inflight: dict[int, mqtt.MQTTMessageInfo] = {}
        direct_info: mqtt.MQTTMessageInfo | None = None
        announced = False
        while not self._stop.is_set():
            result = client.loop(timeout=0.1)
            if direct_info is not None and direct_info.is_published():
                self._direct_pending = None
                direct_info = None
            acked = [row_id for row_id, info in inflight.items() if info.is_published()]
            if acked:
                self._outbox.ack(acked)
                for row_id in acked:
                    del inflight[row_id]
            if result != mqtt.MQTT_ERR_SUCCESS or self._status == "offline":
                return
            if self._status != "connected":
                continue
            with self._lock:
                missing = self._subscriptions.keys() - subscriptions
                handlers = list(self._connect_handlers) if not announced else []
            for topic in missing:
                if client.subscribe(topic, qos=1)[0] != mqtt.MQTT_ERR_SUCCESS:
                    return
                subscriptions.add(topic)
            for handler in handlers:
                handler()
            announced = True
            if direct_info is None:
                if self._direct_pending is None:
                    try:
                        self._direct_pending = self._direct.get_nowait()
                    except Empty:
                        pass
                if self._direct_pending is not None:
                    topic, payload, qos = self._direct_pending
                    direct_info = client.publish(topic, payload, qos=qos)
                    if direct_info.rc != mqtt.MQTT_ERR_SUCCESS:
                        return
            if not inflight:
                for row in self._outbox.peek(_BATCH_SIZE):
                    info = client.publish(row.topic, row.payload_json, qos=row.qos)
                    if info.rc != mqtt.MQTT_ERR_SUCCESS:
                        return
                    inflight[row.id] = info
