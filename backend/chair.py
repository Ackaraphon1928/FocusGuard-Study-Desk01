"""Smart Chair adapter: ``chair_mqtt.ChairClient`` -> FocusGuard engine.

This is the only place FocusGuard talks to the chair. It never subscribes to
``smartchair/v1/...`` topics itself: the ChairClient owns its MQTT 5 connection,
durable receipts and redelivery. The adapter turns the typed library callbacks
into the engine's internal chair sources:

- Occupancy comes from every chair fact (reliable events, retained state and the
  ``occupied`` flag carried by movement batches). Facts are ordered by
  ``(boot_id, seq)`` within one boot and by boot generation (or the Pi's receipt
  time) across boots, so a late or duplicate fact never overrides newer state.
  The chair is event-driven and deep-sleeps while vacant, so occupancy stays
  valid for ``2 x heartbeat + margin`` rather than the engine's short
  ``sensor_stale_seconds``. It becomes unavailable when that horizon passes,
  the bridge reports offline, or this client loses the broker.
- Movement batches (raw MPU6050 counts, only while occupied and moving) become a
  per-axis gyro RMS in degrees per second (131 counts per deg/s). They expire
  shortly after the batch, because silence means the chair stopped moving.

The chair has no wall clock: observation time is the Pi's ``received_at_ms``
(or local receipt time when the bridge clock is untrusted). Facts reach the
engine only in hardware mode; demo mode keeps its simulator.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
import logging
import math
import os
import time
from typing import Literal, Protocol

from chair_mqtt import (
    BridgeStatus,
    BridgeStatusHandler,
    BrokerConfig,
    ChairClient,
    ClientConfig,
    CommandError,
    CommandErrorHandler,
    CommandResult,
    EventHandler,
    MovementBatch,
    MovementHandler,
    MovementLoss,
    MovementLossHandler,
    SeatEvent,
    SensorEvent,
    SensorState,
    SQLiteStorage,
    SQLiteTransaction,
    StateHandler,
    StateSync,
)
from pydantic import SecretStr, ValidationError

from .config import path_from_backend
from .engine import CHAIR_MOVEMENT_SOURCE, CHAIR_SOURCE
from .models import JsonObject

log = logging.getLogger("focusguard.chair")

RAW_PER_DEG_S = 131.0  # MPU6050 at +/-250 deg/s full scale
RAW_PER_G = 16384.0  # MPU6050 at +/-2 g full scale
IMU_UNAVAILABLE_FLAG = 1 << 0
OCCUPANCY_MARGIN_S = 60.0
MOVEMENT_MARGIN_S = 2.0
FINAL_BATCH_S = 1.0  # A final batch (stopped/vacant/disabled) is shown briefly.
DISCONNECT_GRACE_S = 30.0
CONNECT_TIMEOUT_S = 30.0  # "connecting" for this long (as of the last tick) reads "unreachable".
ERROR_SUMMARY_CHARS = 200
FINAL_END_REASONS = frozenset({"stopped", "vacant", "disabled"})

ChairStatus = Literal["disabled", "misconfigured", "starting", "connecting", "connected", "bridge_offline", "unreachable", "error"]
SensorMessage = StateSync | SeatEvent | CommandResult | MovementBatch


class EngineLike(Protocol):
    """The part of ``FocusGuardEngine`` the adapter uses."""

    @property
    def lock(self) -> AbstractContextManager[object]: ...

    @property
    def mode(self) -> str: ...

    last_step: float

    def ingest_internal(
        self, source: str, payload: Mapping[str, object], now: float, *,
        captured: float | None = None, valid_until: float | None = None,
    ) -> object: ...

    def clear_internal(self, source: str) -> None: ...

    def step(self, now: float, telemetry: Mapping[str, object] | None = None) -> Mapping[str, object] | None: ...

    def record_chair_motion_batch(
        self,
        *,
        started_episode: bool,
        duration_s: float,
        gyro_rms: float | None,
        accel_dyn_g: float | None,
    ) -> None: ...

    def record_chair_movement_loss(self, dropped_batches: int, batch_s: float) -> None: ...


class ClientLike(Protocol):
    """The part of ``ChairClient`` the adapter uses (a fake in tests)."""

    @property
    def connected(self) -> bool: ...

    @property
    def ready(self) -> bool: ...

    @property
    def error(self) -> str | None: ...

    def on_event(self, callback: EventHandler[SQLiteTransaction]) -> EventHandler[SQLiteTransaction]: ...

    def on_state(self, callback: StateHandler) -> StateHandler: ...

    def on_movement(self, callback: MovementHandler) -> MovementHandler: ...

    def on_movement_loss(self, callback: MovementLossHandler) -> MovementLossHandler: ...

    def on_bridge_status(self, callback: BridgeStatusHandler) -> BridgeStatusHandler: ...

    def on_command_error(self, callback: CommandErrorHandler) -> CommandErrorHandler: ...

    async def start(self) -> object: ...

    async def stop(self) -> None: ...


@dataclass(frozen=True)
class ChairSettings:
    heartbeat_s: float = 900.0
    movement_batch_s: float = 3.0

    @property
    def occupancy_horizon_s(self) -> float:
        return 2 * self.heartbeat_s + OCCUPANCY_MARGIN_S


@dataclass(frozen=True)
class ChairFact:
    """One sensor observation reduced to what ordering and occupancy need."""

    node_id: str
    boot_id: str
    seq: int
    generation: int | None
    received_ms: int | None
    occupied: bool
    captured: float
    battery_mv: int | None
    health_flags: int
    kind: str

    def is_newer_than(self, other: ChairFact | None) -> bool:
        if other is None:
            return True
        if self.boot_id == other.boot_id:
            return self.seq > other.seq
        if self.generation is not None and other.generation is not None and self.generation != other.generation:
            return self.generation > other.generation
        if self.received_ms is not None and other.received_ms is not None:
            return self.received_ms >= other.received_ms
        return True  # A new boot with no ordering evidence: trust arrival order.


def _generation(value: str | None) -> int | None:
    return int(value, 16) if value else None


def fact_from(message: SensorMessage, *, received_ms: int | None, boot_generation: str | None, now: float) -> ChairFact:
    captured = now if received_ms is None else min(received_ms / 1000, now)
    if boot_generation is None and isinstance(message, StateSync):
        boot_generation = message.boot_generation
    return ChairFact(
        node_id=message.node_id,
        boot_id=message.boot_id,
        seq=message.seq,
        generation=_generation(boot_generation),
        received_ms=received_ms,
        occupied=message.occupied,
        captured=captured,
        battery_mv=message.battery_mv,
        health_flags=message.health_flags,
        kind=message.type,
    )


def transport_hint(port: int, *, plaintext: bool) -> str | None:
    """A fixed hint when the port and the TLS setting disagree; never includes credentials."""
    if not plaintext and port == 1883:
        return "Port 1883 is plain MQTT; set CHAIR_MQTT_PLAINTEXT=true for a loopback broker or use the TLS port 8883."
    if plaintext and port == 8883:
        return "Port 8883 is the TLS MQTT port; set CHAIR_MQTT_PLAINTEXT=false or use the plain port 1883 for a loopback broker."
    return None


def error_summary(error: str | None) -> str | None:
    """The first line of an error, cut to ERROR_SUMMARY_CHARS with a trailing ellipsis."""
    if not error:
        return error
    lines = error.splitlines()
    line = lines[0] if lines else ""
    return line if len(line) <= ERROR_SUMMARY_CHARS else line[:ERROR_SUMMARY_CHARS] + "…"


def gyro_rms(batch: MovementBatch) -> dict[str, float] | None:
    """Per-axis RMS rotation rate of one batch in deg/s; None for an empty batch."""
    if not batch.samples:
        return None
    count = len(batch.samples)
    axes = {"gyro_x": [s.gx for s in batch.samples], "gyro_y": [s.gy for s in batch.samples], "gyro_z": [s.gz for s in batch.samples]}
    return {axis: round(math.sqrt(sum(v * v for v in values) / count) / RAW_PER_DEG_S, 2) for axis, values in axes.items()}


def combined_gyro_rms(batch: MovementBatch) -> float | None:
    """Combined 3-axis RMS rotation rate of one batch in deg/s; None for an empty batch."""
    if not batch.samples:
        return None
    return round(math.sqrt(sum(s.gx * s.gx + s.gy * s.gy + s.gz * s.gz for s in batch.samples) / len(batch.samples)) / RAW_PER_DEG_S, 2)


def accel_rms(batch: MovementBatch) -> dict[str, float] | None:
    """De-meaned per-axis dynamic accel RMS and orientation-invariant dynamic accel in g."""
    if not batch.samples:
        return None
    count = len(batch.samples)
    ax_g = [s.ax / RAW_PER_G for s in batch.samples]
    ay_g = [s.ay / RAW_PER_G for s in batch.samples]
    az_g = [s.az / RAW_PER_G for s in batch.samples]
    mean_x = sum(ax_g) / count
    mean_y = sum(ay_g) / count
    mean_z = sum(az_g) / count
    accel_x = round(math.sqrt(sum((v - mean_x) ** 2 for v in ax_g) / count), 4)
    accel_y = round(math.sqrt(sum((v - mean_y) ** 2 for v in ay_g) / count), 4)
    accel_z = round(math.sqrt(sum((v - mean_z) ** 2 for v in az_g) / count), 4)
    accel_dyn_g = round(
        math.sqrt(sum((math.hypot(s.ax, s.ay, s.az) / RAW_PER_G - 1.0) ** 2 for s in batch.samples) / count),
        4,
    )
    return {
        "accel_x": accel_x,
        "accel_y": accel_y,
        "accel_z": accel_z,
        "accel_dyn_g": accel_dyn_g,
    }


class ChairAdapter:
    """Feed the engine from a ChairClient; safe to construct when disabled."""

    def __init__(
        self,
        engine: EngineLike,
        client: ClientLike | None,
        settings: ChairSettings | None = None,
        status: ChairStatus | None = None,
        error: str | None = None,
        hint: str | None = None,
    ) -> None:
        self.engine = engine
        self.client = client
        self.settings = settings or ChairSettings()
        self._status: ChairStatus = status or ("starting" if client else "disabled")
        self.error = error
        self.hint = hint
        self.bridge_online: bool | None = None
        self.last_fact: ChairFact | None = None
        self.last_movement: ChairFact | None = None
        self._last_captured = 0.0
        self._disconnected_since: float | None = None
        # Both are set only by tick(now): status itself never reads the clock.
        self._connecting_since: float | None = None
        self._last_tick: float | None = None
        self._cleared = False
        self._episode_open = False
        self._episode_until: float | None = None
        self.counters = {"facts": 0, "ignored_facts": 0, "movement_batches": 0, "movement_batches_lost": 0, "command_errors": 0}
        if client is not None:
            client.on_event(self.handle_event)
            client.on_state(self.handle_state)
            client.on_movement(self.handle_movement)
            client.on_movement_loss(self.handle_movement_loss)
            client.on_bridge_status(self.handle_bridge_status)
            client.on_command_error(self.handle_command_error)

    # ----------------------------------------------------------------- setup
    @classmethod
    def from_env(cls, engine: EngineLike) -> ChairAdapter:
        if os.getenv("CHAIR_ENABLED", "false").strip().lower() not in {"1", "true", "yes", "on"}:
            return cls(engine, None)
        try:
            settings = ChairSettings(
                heartbeat_s=float(os.getenv("CHAIR_HEARTBEAT_S", "900")),
                movement_batch_s=float(os.getenv("CHAIR_MOVEMENT_BATCH_S", "3")),
            )
            if not (settings.heartbeat_s > 0 and settings.movement_batch_s > 0):
                raise ValueError("CHAIR_HEARTBEAT_S and CHAIR_MOVEMENT_BATCH_S must be positive")
            config = ClientConfig(
                node_id=os.environ["CHAIR_NODE_ID"],
                bridge_id=os.environ["CHAIR_BRIDGE_ID"],
                consumer_id=os.getenv("CHAIR_CONSUMER_ID", "focusguard-backend"),
            )
            password = os.getenv("CHAIR_MQTT_PASSWORD") or None
            ca_file = os.getenv("CHAIR_MQTT_CA_FILE") or None
            broker = BrokerConfig(
                host=os.getenv("CHAIR_MQTT_HOST", "127.0.0.1"),
                port=int(os.getenv("CHAIR_MQTT_PORT", "8883")),
                client_id=os.getenv("CHAIR_MQTT_CLIENT_ID", "focusguard-chair"),
                ca_file=path_from_backend(ca_file) if ca_file else None,
                username=os.getenv("CHAIR_MQTT_USERNAME") or None,
                password=SecretStr(password) if password else None,
                plaintext=os.getenv("CHAIR_MQTT_PLAINTEXT", "false").strip().lower() in {"1", "true", "yes", "on"},
            )
            database = path_from_backend(os.getenv("CHAIR_DB", "data/chair.sqlite3"))
            database.parent.mkdir(parents=True, exist_ok=True)
            hint = transport_hint(broker.port, plaintext=broker.plaintext)
            client = ChairClient(config, SQLiteStorage(database), broker)
        except (KeyError, ValueError, ValidationError, OSError) as exc:
            # Never log credentials: report the failing setting class only.
            detail = f"missing {exc.args[0]}" if isinstance(exc, KeyError) else type(exc).__name__
            log.error("Smart Chair adapter disabled: invalid CHAIR_* configuration (%s)", detail)
            return cls(engine, None, status="misconfigured", error=detail)
        if hint is not None:
            log.warning("Smart Chair MQTT settings look mismatched: %s", hint)
        return cls(engine, client, settings, hint=hint)

    async def start(self) -> None:
        if self.client is None:
            return
        try:
            await self.client.start()
            self._status = "connecting"
        except Exception as exc:
            self._status, self.error = "error", type(exc).__name__
            log.exception("Smart Chair client failed to start; chair data is unavailable")

    async def stop(self) -> None:
        if self.client is not None and self._status not in {"error", "disabled", "misconfigured"}:
            await self.client.stop()

    # ---------------------------------------------------------------- status
    @property
    def status(self) -> ChairStatus:
        status = self._link_status()
        if status == "connecting" and self._connect_timed_out():
            return "unreachable"
        return status

    def _link_status(self) -> ChairStatus:
        if self.client is None or self._status in {"error", "misconfigured"}:
            return self._status
        if not self.client.connected:
            return "connecting"
        if self.bridge_online is False:
            return "bridge_offline"
        return "connected" if self.client.ready else "connecting"

    def _connect_timed_out(self) -> bool:
        since, last = self._connecting_since, self._last_tick
        return since is not None and last is not None and last - since >= CONNECT_TIMEOUT_S

    def snapshot(self) -> JsonObject:
        fact = self.last_fact
        return {
            "status": self.status,
            "error": error_summary((self.client.error if self.client else None) or self.error),
            "hint": self.hint,
            "connecting_since": self._connecting_since,
            "bridge_online": self.bridge_online,
            "last_fact": None if fact is None else {"type": fact.kind, "occupied": fact.occupied, "boot_id": fact.boot_id, "seq": fact.seq},
            "battery_mv": fact.battery_mv if fact else None,
            "health_flags": fact.health_flags if fact else None,
            "imu_available": None if fact is None else (fact.health_flags & IMU_UNAVAILABLE_FLAG) == 0,
            "episode_open": self._episode_open,
            "occupancy_valid_until": self._valid_until(fact) if fact else None,
            **self.counters,
        }

    def _valid_until(self, fact: ChairFact) -> float:
        return fact.captured + self.settings.occupancy_horizon_s

    def _usable(self, now: float) -> bool:
        connected = self.client is None or self.client.connected
        return connected and self.bridge_online is not False

    # -------------------------------------------------------------- handlers
    async def handle_event(self, event: SensorEvent, transaction: SQLiteTransaction) -> None:
        # Feeding the in-memory engine is idempotent and never raises: raising
        # here would roll the fact back and leave it redelivered forever.
        del transaction  # FocusGuard keeps no chair tables; the library stores the fact.
        self.bridge_online = True
        self._observe(fact_from(event.message, received_ms=event.received_at_ms, boot_generation=event.boot_generation, now=time.time()))

    async def handle_state(self, state: SensorState) -> None:
        self._observe(fact_from(state.message, received_ms=state.received_at_ms, boot_generation=state.boot_generation, now=time.time()))

    async def handle_movement(self, batch: MovementBatch) -> None:
        now = time.time()
        self.counters["movement_batches"] += 1
        fact = fact_from(batch, received_ms=None, boot_generation=None, now=now)
        if not fact.is_newer_than(self.last_movement):
            self.counters["ignored_facts"] += 1
            return
        self.last_movement = fact
        if self._episode_open and self._episode_until is not None and now > self._episode_until:
            self._episode_open = False
        was_episode_open = self._episode_open
        self._observe(fact)
        final = batch.end_reason in FINAL_END_REASONS
        horizon = FINAL_BATCH_S if final else self.settings.movement_batch_s + MOVEMENT_MARGIN_S
        if batch.samples and batch.occupied:
            rates = gyro_rms(batch)
            accels = accel_rms(batch)
            started_episode = not was_episode_open
            self._episode_open = not final
            self._episode_until = (now + horizon) if self._episode_open else None
            merged: dict[str, float] = {**(rates or {}), **(accels or {})}
            gyro_combined = combined_gyro_rms(batch)
            accel_dyn = accels["accel_dyn_g"] if accels else None

            def _apply() -> None:
                self._ingest_movement(merged, now, now + horizon)
                self.engine.record_chair_motion_batch(
                    started_episode=started_episode,
                    duration_s=batch.duration_ms / 1000.0,
                    gyro_rms=gyro_combined,
                    accel_dyn_g=accel_dyn,
                )

            self._feed(_apply)
        else:
            self._episode_open = False
            self._episode_until = None
            self._feed(lambda: self._ingest_movement(None, now, now + horizon))

    async def handle_movement_loss(self, loss: MovementLoss) -> None:
        self.counters["movement_batches_lost"] += loss.dropped_batches
        self._episode_open = False
        self._episode_until = None
        with self.engine.lock:
            if self.engine.mode == "hardware":
                self.engine.record_chair_movement_loss(loss.dropped_batches, self.settings.movement_batch_s)
        log.info("Smart Chair reported %d lost movement batches", loss.dropped_batches)

    async def handle_bridge_status(self, status: BridgeStatus) -> None:
        self.bridge_online = status.status == "online"
        log.info("Smart Chair bridge %s is %s%s", status.bridge_id, status.status, f" ({status.reason})" if status.reason else "")
        if self.bridge_online:
            self.resync(time.time())
        else:
            self._clear()

    async def handle_command_error(self, error: CommandError) -> None:
        self.counters["command_errors"] += 1
        log.warning("Smart Chair command error: %s (retryable=%s)", error.reason, error.retryable)

    # --------------------------------------------------------------- engine
    def _observe(self, fact: ChairFact) -> None:
        if not fact.is_newer_than(self.last_fact):
            self.counters["ignored_facts"] += 1
            return
        self.counters["facts"] += 1
        self.last_fact = fact
        self.resync(time.time())

    def resync(self, now: float) -> None:
        """Re-apply the latest fact (after a mode change, bridge or broker return)."""
        fact = self.last_fact
        if fact is None or not self._usable(now) or now > self._valid_until(fact):
            return
        self._feed(lambda: self._ingest_occupancy(fact, now))

    def tick(self, now: float) -> None:
        """Called by the runtime loop: drop chair data after losing the broker."""
        if self.client is None:
            return
        self._track_connecting(now)
        if self.client.connected:
            if self._disconnected_since is not None:
                self._disconnected_since = None
                self._cleared = False
                self.resync(now)
            return
        if self._disconnected_since is None:
            self._disconnected_since = now
        elif not self._cleared and now - self._disconnected_since >= DISCONNECT_GRACE_S:
            self._clear()

    def _track_connecting(self, now: float) -> None:
        self._last_tick = now
        if self._link_status() != "connecting":
            self._connecting_since = None
        elif self._connecting_since is None:
            self._connecting_since = now

    def _clear(self) -> None:
        self._cleared = True
        self._episode_open = False
        self._episode_until = None
        self._feed(lambda: None, clear=True)

    def _ingest_occupancy(self, fact: ChairFact, now: float) -> None:
        captured = max(fact.captured, self._last_captured)
        self.engine.ingest_internal(
            CHAIR_SOURCE,
            {
                "occupied": 1 if fact.occupied else 0,
                "imu_available": (fact.health_flags & IMU_UNAVAILABLE_FLAG) == 0,
            },
            now,
            captured=captured,
            valid_until=self._valid_until(fact),
        )
        self._last_captured = captured
        if not fact.occupied:
            self._episode_open = False
            self._episode_until = None
            self.engine.clear_internal(CHAIR_MOVEMENT_SOURCE)

    def _ingest_movement(self, rates: dict[str, float] | None, now: float, valid_until: float) -> None:
        if rates is None:
            self.engine.clear_internal(CHAIR_MOVEMENT_SOURCE)
        else:
            self.engine.ingest_internal(CHAIR_MOVEMENT_SOURCE, rates, now, captured=now, valid_until=valid_until)

    def _feed(self, ingest: Callable[[], None], clear: bool = False) -> None:
        engine = self.engine
        try:
            with engine.lock:
                if engine.mode != "hardware":
                    return
                if clear:
                    engine.clear_internal(CHAIR_SOURCE)
                    engine.clear_internal(CHAIR_MOVEMENT_SOURCE)
                else:
                    ingest()
                # The engine hands the sample to its listeners (Influx) itself.
                engine.step(max(time.time(), engine.last_step))
        except Exception:
            log.exception("Smart Chair observation was not applied")
