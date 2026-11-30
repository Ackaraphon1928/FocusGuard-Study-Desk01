"""Optional adapters. Core monitoring never waits for cloud or time-series I/O."""

from collections import deque
from collections.abc import Mapping
from datetime import datetime
import json
import logging
import math
import os
import threading
from typing import cast
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid

import paho.mqtt.client as mqtt
from google.auth import default as google_credentials  # pyright: ignore[reportUnknownVariableType]
from google.auth.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession
from paho.mqtt.client import ConnectFlags, DisconnectFlags
from paho.mqtt.enums import CallbackAPIVersion
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode
from requests import Response

from ._narrow import json_object
from .engine import GYRO_AXES, FocusGuardEngine, iso
from .events import EventType
from .models import ACCEL_FIELDS, VISION_SOURCES, EventMetadata, EventRecord
from .session_summary import summary_from_legacy_record
from .study_score import VERSION as SCORE_VERSION

log = logging.getLogger("focusguard")


def enabled(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


class SessionNotFound(KeyError):
    """The requested session does not exist."""


class MqttBridge:
    """Connection to the Mosquitto broker. It only publishes hardware-mode events."""

    EVENT_TOPIC = "focusguard/system/event"

    def __init__(self) -> None:
        self.status = "not_configured"
        self.client: mqtt.Client | None = None
        self.error: str | None = None

    def start(self) -> None:
        if not enabled("MQTT_ENABLED"):
            return
        try:
            client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id="focusguard-backend-" + uuid.uuid4().hex[:8])
            username = os.getenv("MQTT_USERNAME")
            if username:
                client.username_pw_set(username, os.getenv("MQTT_PASSWORD"))
            if enabled("MQTT_TLS"):
                client.tls_set()  # pyright: ignore[reportUnknownMemberType] -- paho annotates cert_reqs with an unresolved type
            client.on_connect = self._connected
            client.on_disconnect = self._disconnected
            client.on_connect_fail = self._connect_failed
            client.reconnect_delay_set(min_delay=1, max_delay=30)
            self.client = client
            self.status = "connecting"
            client.connect_async(os.getenv("MQTT_HOST", "127.0.0.1"), int(os.getenv("MQTT_PORT", "1883")), 30)
            client.loop_start()
        except Exception as exc:
            self.status = "offline"
            self.error = type(exc).__name__
            log.warning("MQTT adapter unavailable: %s", type(exc).__name__)

    def _connected(self, client: mqtt.Client, userdata: object, flags: ConnectFlags, reason_code: ReasonCode, properties: Properties | None) -> None:
        self.status = "offline" if reason_code.is_failure else "connected"

    def _disconnected(self, client: mqtt.Client, userdata: object, flags: DisconnectFlags, reason_code: ReasonCode, properties: Properties | None) -> None:
        self.status = "offline"

    def _connect_failed(self, client: mqtt.Client, userdata: object) -> None:
        self.status = "offline"

    def publish_event(self, event: EventRecord) -> None:
        """Queue one event for the broker (non-blocking); dropped while disconnected."""
        client = self.client
        if self.status != "connected" or client is None:
            return
        client.publish(self.EVENT_TOPIC, json.dumps(event), qos=1, retain=False)

    def stop(self) -> None:
        # The hardware runtime turns the buzzer off; the bridge only disconnects.
        if self.client:
            self.client.disconnect()
            self.client.loop_stop()


class InfluxWriter:
    """Bounded retry queue; SQLite remains the durable source during outages."""
    def __init__(self) -> None:
        self.url = os.getenv("INFLUX_URL", "").rstrip("/")
        self.token = os.getenv("INFLUX_TOKEN", "")
        self.status = "not_configured"
        self.error: str | None = None
        self.pending: deque[Mapping[str, object]] = deque(maxlen=5000)
        self.lock = threading.Lock()
        self.shutdown = threading.Event()
        self.thread: threading.Thread | None = None
        self.dropped = 0
        self.written = 0

    def start(self) -> None:
        if not self.url or not self.token:
            return
        self.status = "connecting"
        self.thread = threading.Thread(target=self._run, name="focusguard-influx", daemon=True)
        self.thread.start()

    def enqueue(self, point: Mapping[str, object]) -> None:
        if not self.thread:
            return
        with self.lock:
            if len(self.pending) == self.pending.maxlen:
                self.dropped += 1
            self.pending.append(point)

    def enqueue_event(self, event: EventRecord) -> None:
        self.enqueue({**event, "measurement": "desk_events"})

    @staticmethod
    def _quoted(value: object) -> str:
        # Influx line protocol records are newline delimited. Do not permit
        # event text to inject a second measurement or an unterminated string.
        return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ") + '"'

    @staticmethod
    def _tag(value: object) -> str:
        return str(value).replace("\\", "\\\\").replace("\r", " ").replace("\n", " ").replace(",", "\\,").replace(" ", "\\ ").replace("=", "\\=")

    @staticmethod
    def _epoch_ms(timestamp: object) -> int:
        return int(datetime.fromisoformat(str(timestamp).replace("Z", "+00:00")).timestamp() * 1000)

    @staticmethod
    def event_line(event: Mapping[str, object]) -> str:
        mode = "hardware" if event.get("mode") == "hardware" else "demo"
        tags = ",".join(f"{key}={InfluxWriter._tag(value)}" for key, value in (
            ("mode", mode), ("event_type", event["event_type"]), ("severity", event.get("severity", "info")),
        ))
        fields = "message=" + InfluxWriter._quoted(event["message"])
        vision_source = event.get("vision_source")
        if vision_source in VISION_SOURCES:
            fields += ",vision_source=" + InfluxWriter._quoted(vision_source)
        vision_input = event.get("vision_input")
        if vision_input in {"python_backend", "pc_camera"}:
            fields += ",vision_input=" + InfluxWriter._quoted(vision_input)
        if event.get("session_id"):
            fields += ",session_id=" + InfluxWriter._quoted(event["session_id"])
        timestamp = InfluxWriter._epoch_ms(event["timestamp"])
        return f"desk_events,{tags} {fields} {timestamp}"

    @staticmethod
    def line(point: Mapping[str, object]) -> str:
        if point.get("measurement") == "desk_events":
            return InfluxWriter.event_line(point)
        fields: list[str] = []
        for key in (
            "score", "score_coverage_percent", "occupancy_input", "noise_dbfs", *GYRO_AXES,
            *ACCEL_FIELDS, "temperature_c", "humidity_percent", "lux_estimate", "fps",
            "vision_confidence", "session_seconds",
        ):
            value = point.get(key)
            if value is not None and isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value):
                fields.append(f"{key}={float(value)}")
        posture = str(point.get("posture", "UNKNOWN"))
        fields.extend(["posture=" + InfluxWriter._quoted(posture), "good_posture=" + str(posture == "GOOD").lower()])
        vision_source = point.get("vision_source")
        if vision_source in VISION_SOURCES:
            fields.append("vision_source=" + InfluxWriter._quoted(vision_source))
        vision_input = point.get("vision_input")
        if vision_input in {"python_backend", "pc_camera"}:
            fields.append("vision_input=" + InfluxWriter._quoted(vision_input))
        for key in ["occupied", "person_detected", "vision_available", "buzzer", "session_active"]:
            value = point.get(key)
            if isinstance(value, bool):
                fields.append(f"{key}={str(value).lower()}")
        timestamp = InfluxWriter._epoch_ms(point["timestamp"])
        mode = "hardware" if point.get("mode") == "hardware" else "demo"
        tags = f"mode={mode}"
        if point.get("score_version") == SCORE_VERSION:
            tags += f",score_version={SCORE_VERSION}"
        return f"desk_conditions,{tags} " + ",".join(fields) + f" {timestamp}"

    def _run(self) -> None:
        query = urlencode({"org": os.getenv("INFLUX_ORG", "focusguard"), "bucket": os.getenv("INFLUX_BUCKET", "focusguard"), "precision": "ms"})
        while True:
            with self.lock:
                batch = list(self.pending)[:100]
            if not batch:
                if self.shutdown.is_set():
                    break
                self.shutdown.wait(.5)
                continue
            try:
                request = Request(self.url + "/api/v2/write?" + query, data="\n".join(self.line(p) for p in batch).encode(), headers={"Authorization": "Token " + self.token, "Content-Type": "text/plain; charset=utf-8"}, method="POST")
                with urlopen(request, timeout=3) as response:
                    if response.status not in {200, 204}:
                        raise OSError("Influx write failed")
                with self.lock:
                    # Only remove points still at the queue head. Overflow is
                    # explicitly counted, and every original remains in SQLite.
                    for point in batch:
                        if self.pending and self.pending[0] is point:
                            self.pending.popleft()
                self.written += len(batch)
                self.status = "connected"
                self.error = None
            except Exception as exc:
                self.status = "offline"
                self.error = type(exc).__name__
                if self.shutdown.is_set():
                    break
                self.shutdown.wait(5)

    def stop(self) -> None:
        self.shutdown.set()
        if self.thread:
            self.thread.join(timeout=4)


Aggregates = Mapping[str, float | int | None]


SYSTEM_PROMPT = "You are FocusGuard's study desk assistant. In at most 120 words, summarize only the supplied aggregate statistics and offer 2 practical ergonomic or environmental suggestions. Never infer mental focus or medical outcomes. Missing values are unknown. Do not invent measurements."
SUMMARY_MODEL = "gemini-3.1-flash-lite"


def summary_client() -> AuthorizedSession:
    credentials, _ = cast(
        tuple[Credentials, str | None],
        google_credentials(scopes=["https://www.googleapis.com/auth/cloud-platform"]),
    )
    return AuthorizedSession(credentials, refresh_timeout=8)


def response_text(result: object) -> str:
    """Join the visible text in the first complete Gemini candidate."""
    candidates = (json_object(result) or {}).get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return ""
    candidate = json_object(cast(list[object], candidates)[0]) or {}
    if candidate.get("finishReason") != "STOP":
        return ""
    parts = (json_object(candidate.get("content")) or {}).get("parts")
    blocks = cast(list[object], parts) if isinstance(parts, list) else []
    texts: list[str] = []
    for block in blocks:
        part = json_object(block) or {}
        text = part.get("text")
        if not part.get("thought") and isinstance(text, str):
            texts.append(text)
    return "\n".join(texts).strip()


class SummaryService:
    def __init__(self, engine: FocusGuardEngine) -> None:
        self.engine = engine
        self.project = os.getenv("GEMINI_SUMMARY_PROJECT", "")
        self.last_status = "not_configured" if not self.project else "configured"

    @staticmethod
    def local_summary(stats: Aggregates) -> str:
        duration = stats.get("session_minutes") or 0
        score = stats.get("study_condition_score")
        posture = stats.get("good_posture_percent")
        temperature = stats.get("average_temperature")
        opening = f"You spent {duration:g} minutes at the desk. "
        opening += f"Your average Study Condition Score was {score:g}/100. " if score is not None else "There were not enough sensor observations to calculate a session score. "
        if posture is not None:
            opening += f"Good posture was observed for {posture:g}% of reliable pose observations. "
        suggestions: list[str] = []
        if stats.get("slouch_events"):
            suggestions.append("Use posture reminders as a cue to adjust your position and take short movement breaks.")
        if (stats.get("noise_warning_minutes") or 0) >= 1:
            suggestions.append("Consider a quieter study space when possible.")
        if temperature is not None and temperature > 28:
            suggestions.append("A cooler desk environment may feel more comfortable.")
        if not stats.get("breaks") and duration >= 20:
            suggestions.append("Plan a short break during your next session.")
        if not suggestions:
            suggestions.append("Keep your desk setup consistent and take regular screen and movement breaks.")
        return opening + " ".join(suggestions[:3])

    def generate(self, session_id: str, now: float, allow_cloud: bool = True) -> dict[str, object]:
        with self.engine.lock:
            session = self.engine.store.get_session(session_id)
            if not session:
                raise SessionNotFound("Session not found")
            stats = self.engine.session_aggregates(session)
            consent = self.engine.settings.cloud_ai_consent and allow_cloud
        text = self.local_summary(stats)
        source = "local"
        sent = False
        reason = "Cloud sharing is off. Summary generated locally from aggregate statistics."
        if consent and not self.project:
            reason = "Gemini is not configured. Summary generated locally."
        elif consent:
            try:
                url = (
                    f"https://aiplatform.googleapis.com/v1/projects/{self.project}"
                    f"/locations/global/publishers/google/models/{SUMMARY_MODEL}:generateContent"
                )
                with summary_client() as client:
                    with self.engine.lock:
                        if not self.engine.settings.cloud_ai_consent:
                            raise PermissionError("Consent revoked")
                    sent = True
                    response = cast(Response, client.request("POST", url, json={  # pyright: ignore[reportUnknownMemberType]
                        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                        "contents": [{"role": "user", "parts": [{"text": json.dumps(stats)}]}],
                        "generationConfig": {
                            "maxOutputTokens": 512, "temperature": 0.2,
                            "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                        },
                    }, timeout=20, max_allowed_time=30))
                    response.raise_for_status()
                    generated = response_text(response.json())
                if not generated:
                    raise ValueError("Empty Gemini response")
                text = generated
                source = "gemini"
                reason = "Gemini received aggregate statistics only."
                self.last_status = "connected"
            except PermissionError:
                sent = False
                reason = "Cloud consent was revoked. Summary generated locally."
            except Exception as exc:
                self.last_status = "offline"
                reason = "Gemini was unavailable. Local summary generated; monitoring continues."
                log.warning("Summary fallback: %s", type(exc).__name__)
        with self.engine.lock:
            # Refresh the latest counters if a current session advanced while the
            # external model was answering; never overwrite them with old totals.
            latest = self.engine.store.get_session(session_id) or session
            latest.update(summary=text, summary_source=source, summary_generated_at=iso(now), summary_note=reason)
            self.engine.store.save_session(latest, latest.get("started_epoch", now))
            if self.engine.session and self.engine.session["id"] == session_id:
                self.engine.session.update(summary=text, summary_source=source, summary_generated_at=iso(now), summary_note=reason)
            metadata: EventMetadata = {"session_id": session_id, "source": source,
                                       "mode": session.get("mode", self.engine.mode),
                                       "vision_input": session.get("vision_input")}
            if "vision_source" in session:
                metadata["vision_source"] = session["vision_source"]
            message = "Session summary created with Gemini." if source == "gemini" else "Session summary created locally."
            self.engine.event(EventType.SUMMARY_CREATED, message, now, **metadata)
            structured_summary = summary_from_legacy_record(latest, now=now)
        return {
            "session_id": session_id,
            "summary": text,
            "summary_source": source,
            "source": source,
            "cloud_sent": sent,
            "aggregates": stats,
            "structured_summary": structured_summary,
            "note": reason,
        }
