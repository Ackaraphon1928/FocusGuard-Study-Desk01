"""FastAPI HTTP service and same-origin dashboard host."""

import asyncio
from contextlib import asynccontextmanager, suppress
import csv
import io
import logging
import os
from pathlib import Path
import time
from datetime import UTC, datetime
from typing import Awaitable, Callable, Literal, cast, get_args
from urllib.parse import urlsplit

from anyio import CancelScope

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from parentsense_contracts.family import AgeProfile
from pydantic import BaseModel, ConfigDict, Field

from .chair import ChairAdapter
from .config import BACKEND_DIR, configured_path, database_path, load_backend_env, parentsense_dev, parentsense_enabled
from .engine import VISION_SOURCE, FocusGuardEngine
from .hardware_runtime import HardwareRuntime
from .integrations import InfluxWriter, MqttBridge, SessionNotFound, SummaryService
from .sinks import BuzzerSink, MqttEventSink
from .storage import Store
from .logging_config import configure_logging
from .parentsense.api import (
    LOCKED_RESPONSE, SETTINGS_RESPONSES, build_router as build_parentsense_router, check_lock, guard_settings,
    lock_guard, refuse_if_locked,
)
from .parentsense.clock import clock_from_env
from .parentsense.runtime import ParentSenseRuntime
from .models import (
    ApiRuntimeState, EngineState, EventRecord, HistoryBucket, JsonObject, ObservedMetrics, RuntimeHealthState,
    RuntimeState, SamplePoint, SessionEndedResponse, SessionRecord, Settings,
    SummaryResponse, TrackerState, VisionSnapshot,
)
from .session_summary import filter_reportable_sessions
from .vision.service import LocalVisionService, unavailable_metadata
from .vision.input_mode import InputModeCoordinator

# Most intervals one /api/history/buckets answer may hold; keeps the response small whatever the window.
MAX_HISTORY_BUCKETS = 2000

log = logging.getLogger("focusguard")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyRequest(StrictModel):
    pass


class ControlRequest(StrictModel):
    action: Literal["start", "pause", "resume", "end", "break", "finish_break"]


class DemoRequest(StrictModel):
    scenario: Literal["normal", "slouch", "lean_forward", "lean_side", "movement", "noisy", "hot", "away", "camera_offline", "occluded", "network_offline"]


class ModeRequest(StrictModel):
    mode: Literal["demo", "hardware"]


class VisionSourceRequest(StrictModel):
    source: Literal["simulated", "pc_camera"]


class VisionStartRequest(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    camera_index: int = Field(default=0, ge=0, le=16)
    view: Literal["front", "side"] = "front"


class VisionViewRequest(StrictModel):
    view: Literal["front", "side"]


class VisionPreviewRequest(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


class VisionInputRequest(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["python_backend", "pc_camera"]
    view: Literal["front", "side"] | None = None
    token: str | None = Field(default=None, min_length=1, max_length=256)


VisionFactory = Callable[[Callable[[JsonObject], None]], LocalVisionService]


class Runtime:
    def __init__(self, db_path: str | Path | None = None, mode: str | None = None,
                 vision_factory: VisionFactory | None = None,
                 hardware_factory: Callable[[], HardwareRuntime] | None = None,
                 parentsense: bool = False) -> None:
        db_path = db_path or database_path()
        self.store = Store(db_path)
        self.engine = FocusGuardEngine(self.store, mode=mode or os.getenv("FOCUSGUARD_MODE", "demo"), now=time.time())
        self.mqtt = MqttBridge()
        self.influx = InfluxWriter()
        self.summary = SummaryService(self.engine)
        # The Smart Chair is reached only through chair_mqtt.ChairClient.
        self.chair = ChairAdapter.from_env(self.engine)
        self.hardware = (hardware_factory or HardwareRuntime.from_env)()
        # Every recorded sample reaches Influx once, whichever path stepped the engine.
        self.engine.add_sample_listener(self._record_sample)
        self.engine.add_sink(MqttEventSink(self.mqtt))
        if self.hardware.buzzer is not None:
            self.buzzer_sink = BuzzerSink(
                self.hardware.buzzer, enabled=lambda: self.engine.settings.buzzer_enabled,
                gentle=self._elementary_desk,
            )
            self.engine.add_sink(self.buzzer_sink)
        self.tick_count = 0
        self.last_error: str | None = None
        self.event_cursor = self.store.latest_event_cursor()
        self.summary_tasks: dict[str, asyncio.Task[dict[str, object] | None]] = {}
        self.camera_mode: str | None = None
        self.vision_controls = asyncio.Lock()
        if vision_factory is None:
            self.vision = LocalVisionService(self._receive_vision_metadata, profile=self.hardware.profile,
                                             tracker=self.hardware.tracker, servo=self.hardware.servo,
                                             keep_desk=parentsense)
        else:
            self.vision = vision_factory(self._receive_vision_metadata)
        self.vision_input = InputModeCoordinator(self)
        # Built only when enabled: a disabled desk creates no ParentSense tables or objects.
        self.parentsense = ParentSenseRuntime(
            db_path=db_path, engine=self.engine, store=self.store, clock=clock_from_env(),
            dev=parentsense_dev(), state=self.state, switch_mode=self.switch_mode,
            preview_off=self.disable_preview, desk=self.vision.latest_desk,
            hold_pan=self.vision.hold_pan, release_pan=self.vision.release_pan,
            handin_frame=self.vision.held_pan_frame,
        ) if parentsense else None

    def _elementary_desk(self) -> bool:
        """Whether the guardian's rules make this an elementary-age desk (gentler beeps)."""
        rules = None if self.parentsense is None else self.parentsense.family_rules()
        return rules is not None and rules.age_profile is AgeProfile.elementary

    def _record_sample(self, point: SamplePoint) -> None:
        self.influx.enqueue(point)

    def _receive_vision_metadata(self, metadata: JsonObject) -> None:
        """Native worker -> engine; obsolete workers cannot cross mode boundaries."""
        with self.engine.lock:
            if self.camera_mode is None or self.camera_mode != self.engine.mode:
                return
            if self.engine.mode == "demo" and self.engine.vision_source != "pc_camera":
                return
            now = time.time()
            if self.engine.mode == "demo":
                self.engine.ingest_pc_vision(metadata, now)
            else:
                self.engine.ingest_internal(VISION_SOURCE, metadata, now)
            self.engine.step(now)

    def start_vision(self, camera_index: int = 0, view: str = "front") -> JsonObject:
        if self.vision_input.active:
            raise RuntimeError("Close PC camera mode before starting the backend camera")
        snapshot = self.vision.snapshot()
        if snapshot["status"] in {"loading", "running"}:
            if snapshot["cameraIndex"] != camera_index or snapshot["view"] != view:
                raise RuntimeError("Stop the active camera before changing its camera index or initial view")
            return snapshot
        if self.engine.mode == "demo":
            self.engine.set_vision_source("pc_camera", time.time())
        self.camera_mode = self.engine.mode
        try:
            return self.vision.start(camera_index=camera_index, view=view)
        except Exception:
            self._receive_vision_metadata(unavailable_metadata())
            self.camera_mode = None
            raise

    def stop_vision(self) -> JsonObject:
        with self.engine.lock:
            owner = self.camera_mode
            self.camera_mode = None
            if owner == self.engine.mode and (owner == "hardware" or self.engine.vision_source == "pc_camera"):
                now = time.time()
                if owner == "demo":
                    self.engine.ingest_pc_vision(unavailable_metadata(), now)
                else:
                    self.engine.ingest_internal(VISION_SOURCE, unavailable_metadata(), now)
                self.engine.step(now)
        return self.vision.stop()

    async def process_events(self) -> None:
        """Forward each newly persisted event once, and schedule ended summaries.

        An SQLite row cursor avoids dropping an event burst between API ticks.
        Cloud permission is captured when the session actually ends and checked
        again by the summary service immediately before a remote request.
        """
        for cursor, event in self.store.events_after(self.event_cursor):
            self.influx.enqueue_event(event)
            if event.get("event_type") == "SESSION_ENDED":
                session_id = event.get("session_id")
                session = self.store.get_session(session_id) if session_id else None
                if session_id and session and not session.get("summary") and session_id not in self.summary_tasks:
                    allow_cloud = bool(self.engine.settings.cloud_ai_consent and self.summary.project)
                    task = asyncio.create_task(self._automatic_summary(session_id, allow_cloud))
                    self.summary_tasks[session_id] = task
                    task.add_done_callback(lambda finished, key=session_id: self.summary_tasks.pop(key, None))
            self.event_cursor = cursor

    async def _automatic_summary(self, session_id: str, allow_cloud: bool) -> dict[str, object] | None:
        try:
            return await asyncio.to_thread(self.summary.generate, session_id, time.time(), allow_cloud)
        except Exception:
            log.exception("Automatic session summary failed; saved statistics remain available")
            return None

    async def wait_summaries(self) -> None:
        """Drain pending summaries before closing their local SQLite store."""
        while self.summary_tasks:
            await asyncio.gather(*list(self.summary_tasks.values()), return_exceptions=True)

    def state(self) -> RuntimeState:
        state = self.engine.state(time.time())
        health = state["health"]
        snapshot = self.vision_input.snapshot()
        vision_runtime: JsonObject = {key: snapshot[key] for key in ("status", "delegate", "cameraIndex", "view", "previewEnabled")}
        vision_runtime["inputMode"] = snapshot["inputMode"]
        tracker_state = snapshot["trackerState"]
        vision_runtime["trackerState"] = tracker_state if tracker_state in get_args(TrackerState) else None
        vision_runtime["cameraMoving"] = snapshot["cameraMoving"] is True
        return {
            **state,
            "health": {
                **health,
                "mqtt": "demo" if self.engine.mode == "demo" else self.mqtt.status,
                "influxdb": self.influx.status,
                "ai": "consent_required" if not self.engine.settings.cloud_ai_consent else self.summary.last_status,
                "service": "running" if not self.last_error else "degraded",
                "influx_pending": len(self.influx.pending),
                "influx_dropped": self.influx.dropped,
                "chair": self.chair.status,
            },
            "chair": self.chair.snapshot(),
            "hardware": self.hardware.snapshot(),
            "vision_runtime": vision_runtime,
        }

    async def disable_preview(self) -> None:
        """Turn the optional camera preview off (a ParentSense window never shows it)."""
        async with self.vision_controls:
            self.vision.set_preview(False)

    async def switch_mode(self, mode: str) -> EngineState:
        """The one mode-switch path: ``/api/mode`` and a ParentSense assignment start both use it."""
        async with self.vision_controls:
            if mode != self.engine.mode:
                await self.vision_input.cancel()
                await asyncio.to_thread(self.stop_vision)
            # An explicit safe command clears physical outputs before demo mode.
            if self.engine.mode == "hardware" and mode == "demo":
                self.engine.actuators.update(buzzer=False)
                self.hardware.buzzer_off()
            result = self.engine.set_mode(mode, time.time())
            await asyncio.to_thread(self.hardware.sync_mode, mode)
            if mode == "hardware":
                self.chair.resync(time.time())
                result = self.engine.state(time.time())
            await self.process_events()
            return result

    async def tick(self) -> None:
        """One runtime tick: feed the Pi sensors and chair, step, forward new events."""
        await asyncio.to_thread(self.hardware.sync_mode, self.engine.mode)
        self.hardware.pump(self.engine, time.time())
        self.chair.tick(time.time())
        self.engine.step(time.time())
        if self.parentsense is not None:
            try:
                await self.parentsense.tick(datetime.fromtimestamp(time.time(), UTC))
            except Exception:
                log.exception("ParentSense tick failed; retrying next tick")
        await self.process_events()
        self.tick_count += 1
        if self.tick_count % 3600 == 0:
            self.store.prune(time.time() - 30 * 86400)

    async def loop(self) -> None:
        while True:
            try:
                await self.tick()
                self.last_error = None
            except Exception as exc:
                self.last_error = type(exc).__name__
                log.exception("Runtime tick failed; retrying next tick")
            await asyncio.sleep(.25)


def create_app(db_path: str | Path | None = None, mode: str | None = None, background: bool = True,
               frontend_dir: str | Path | None = None, vision_factory: VisionFactory | None = None,
               hardware_factory: Callable[[], HardwareRuntime] | None = None,
               parentsense: bool | None = None) -> FastAPI:
    """``parentsense`` mounts the ParentSense API; None follows PARENTSENSE_ENABLED."""
    load_backend_env()
    enabled = parentsense_enabled() if parentsense is None else parentsense

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        configure_logging()
        runtime = Runtime(db_path, mode, vision_factory, hardware_factory, parentsense=enabled)
        application.state.runtime = runtime
        application.state.parentsense = runtime.parentsense
        runtime.mqtt.start()
        runtime.influx.start()
        await runtime.chair.start()
        runtime.hardware.start()
        await asyncio.to_thread(runtime.hardware.sync_mode, runtime.engine.mode)
        runtime.engine.step(time.time())
        task = asyncio.create_task(runtime.loop()) if background else None
        try:
            if runtime.parentsense is not None:
                runtime.parentsense.start_cloud()
            if os.getenv("VISION_AUTOSTART", "false").lower() == "true":
                if runtime.engine.mode != "hardware":
                    log.warning("VISION_AUTOSTART ignored in demo mode; start the camera explicitly from the dashboard")
                else:
                    runtime.start_vision(int(os.getenv("CAMERA_INDEX", "0")), os.getenv("CAMERA_VIEW", "front"))
            yield
        finally:
            # A disconnect/idle watchdog may already be restoring a native
            # camera. Finish that handoff before the final shutdown stop.
            async with runtime.vision_controls:
                await runtime.vision_input.cancel()
                await asyncio.to_thread(runtime.stop_vision)
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            await asyncio.to_thread(runtime.hardware.stop)
            runtime.mqtt.stop()
            await runtime.chair.stop()
            await runtime.process_events()
            await runtime.wait_summaries()
            await runtime.process_events()
            runtime.influx.stop()
            if runtime.parentsense is not None:
                await asyncio.to_thread(runtime.parentsense.close)
            runtime.store.close()

    application = FastAPI(title="FocusGuard", version="1.0.0", description="Local-first smart desk prototype. Engineering condition score; no mental-focus inference.", lifespan=lifespan, generate_unique_id_function=lambda route: route.name)

    @application.middleware("http")
    async def local_boundary(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Same-origin mutations prevent a random remote page from changing local
        # device controls. CLI/device clients without Origin remain supported.
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
                return JSONResponse(status_code=403, content={"detail": "Cross-origin device control is disabled"})
            length = request.headers.get("content-length")
            if length and (not length.isdigit() or int(length) > 16384):
                return JSONResponse(status_code=413, content={"detail": "Only small metadata requests are accepted"})
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @application.exception_handler(ValueError)
    async def value_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    def runtime() -> Runtime:
        return cast(Runtime, application.state.runtime)

    @application.get("/api/vision/status", response_model=VisionSnapshot)
    async def vision_status():
        return runtime().vision_input.snapshot()

    @application.post("/api/vision/input", response_model=VisionSnapshot, dependencies=[Depends(lock_guard("POST /api/vision/input"))], responses=LOCKED_RESPONSE)
    async def vision_input(data: VisionInputRequest):
        owner = runtime()
        async with owner.vision_controls:
            if data.mode == "pc_camera":
                if data.token is not None:
                    raise HTTPException(422, "A token is only accepted when closing PC camera mode")
                try:
                    result = await owner.vision_input.activate(data.view or str(owner.vision.snapshot()["view"]))
                except RuntimeError as exc:
                    raise HTTPException(409, str(exc))
            else:
                if owner.vision_input.active and not owner.vision_input.owns(data.token):
                    raise HTTPException(409, "Only the active PC camera client can restore its backend camera profile")
                result = await owner.vision_input.restore()
            await owner.process_events()
            return result

    @application.post("/api/vision/start", response_model=VisionSnapshot, dependencies=[Depends(lock_guard("POST /api/vision/start"))], responses=LOCKED_RESPONSE)
    async def vision_start(data: VisionStartRequest):
        async with runtime().vision_controls:
            try:
                await asyncio.to_thread(runtime().start_vision, data.camera_index, data.view)
            except RuntimeError as exc:
                raise HTTPException(409, str(exc))
            await runtime().process_events()
            return runtime().vision_input.snapshot()

    @application.post("/api/vision/stop", response_model=VisionSnapshot, dependencies=[Depends(lock_guard("POST /api/vision/stop"))], responses=LOCKED_RESPONSE)
    async def vision_stop(data: EmptyRequest = EmptyRequest()):
        async with runtime().vision_controls:
            await runtime().vision_input.cancel()
            await asyncio.to_thread(runtime().stop_vision)
            await runtime().process_events()
            return runtime().vision_input.snapshot()

    @application.post("/api/vision/calibrate", response_model=VisionSnapshot, dependencies=[Depends(lock_guard("POST /api/vision/calibrate"))], responses=LOCKED_RESPONSE)
    async def vision_calibrate(data: EmptyRequest = EmptyRequest()):
        async with runtime().vision_controls:
            try:
                runtime().vision.calibrate()
                return runtime().vision_input.snapshot()
            except RuntimeError as exc:
                raise HTTPException(409, str(exc))

    @application.post("/api/vision/view", response_model=VisionSnapshot, dependencies=[Depends(lock_guard("POST /api/vision/view"))], responses=LOCKED_RESPONSE)
    async def vision_view(data: VisionViewRequest):
        async with runtime().vision_controls:
            runtime().vision.set_view(data.view)
            return runtime().vision_input.snapshot()

    @application.post("/api/vision/preview", response_model=VisionSnapshot, responses=LOCKED_RESPONSE)
    async def vision_preview(data: VisionPreviewRequest, request: Request):
        if data.enabled:  # turning the preview off is cleanup, never a violation
            check_lock(request, "POST /api/vision/preview")
        async with runtime().vision_controls:
            runtime().vision.set_preview(data.enabled)
            return runtime().vision_input.snapshot()

    @application.get("/api/vision/preview.mjpeg", include_in_schema=False)
    async def vision_preview_stream(request: Request):
        origin = request.headers.get("origin")
        if request.headers.get("sec-fetch-site") == "cross-site" or (origin and origin.rstrip("/") != str(request.base_url).rstrip("/")):
            raise HTTPException(403, "Camera preview is restricted to this dashboard origin")
        refuse_if_locked(request)  # no preview in a window; a leftover tab is not a violation
        if not runtime().vision.snapshot()["previewEnabled"]:
            raise HTTPException(409, "Enable the optional local camera preview first")

        async def frames():
            while not await request.is_disconnected():
                snapshot = runtime().vision.snapshot()
                if not snapshot["previewEnabled"] or snapshot["status"] not in {"loading", "running"}:
                    break
                jpeg = runtime().vision.preview_jpeg()
                if jpeg:
                    yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n"
                await asyncio.sleep(.1)
        return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin", "X-Accel-Buffering": "no"})

    @application.get("/api/state", response_model=ApiRuntimeState)
    async def state():
        return runtime().state()

    @application.get("/api/health", response_model=RuntimeHealthState)
    async def health():
        return runtime().state()["health"]

    @application.get("/api/history", response_model=list[SamplePoint | JsonObject])
    async def history(minutes: float = Query(60, ge=1, le=43200), limit: int = Query(3600, ge=1, le=10000), mode: Literal["demo", "hardware"] | None = None):
        """Read stored samples. Older rows may omit or add fields and are returned unchanged."""
        # Old databases can contain partial or extended records. Return the
        # stored JSON unchanged instead of filtering it through today's model.
        return JSONResponse(runtime().store.history(time.time() - minutes * 60, limit, mode=mode))

    @application.get("/api/history/buckets", response_model=list[HistoryBucket])
    async def history_buckets(
        minutes: float = Query(..., ge=1, le=43200), bucket_seconds: int = Query(..., ge=10, le=86400),
        origin: float = Query(0, ge=0, allow_inf_nan=False), mode: Literal["demo", "hardware"] | None = None,
    ):
        """Stored samples aggregated per interval: means, the loudest noise, occupied and good-posture shares.

        Intervals start at ``origin`` plus a multiple of ``bucket_seconds`` (epoch seconds). The raw
        ``/api/history`` list stops at 10,000 samples; this covers the whole window, up to 2,000 intervals.
        """
        if minutes * 60 / bucket_seconds > MAX_HISTORY_BUCKETS:
            raise HTTPException(422, f"{minutes:g} minutes in {bucket_seconds} s intervals is more than {MAX_HISTORY_BUCKETS} intervals. Use longer intervals.")
        return JSONResponse(runtime().store.history_buckets(time.time() - minutes * 60, bucket_seconds, origin, mode=mode))

    @application.get("/api/sessions", response_model=list[SessionRecord | JsonObject])
    async def sessions(limit: int = Query(200, ge=1, le=1000), mode: Literal["demo", "hardware"] | None = None, reportable_only: bool = False):
        """Read stored sessions, including older records with incomplete or additional fields."""
        rows = runtime().store.sessions(limit, mode=mode)
        return JSONResponse(filter_reportable_sessions(rows) if reportable_only else rows)

    @application.get("/api/sessions/{session_id}", response_model=SessionRecord | JsonObject)
    async def session_detail(session_id: str):
        """Read one stored session without changing fields from earlier versions."""
        result = runtime().store.get_session(session_id)
        if not result:
            raise HTTPException(404, "Session not found")
        return JSONResponse(result)

    @application.get("/api/events", response_model=list[EventRecord | JsonObject])
    async def events(limit: int = Query(200, ge=1, le=5000), mode: Literal["demo", "hardware"] | None = None, since: float | None = Query(None, ge=0, allow_inf_nan=False)):
        """Read stored events, newest first, including older records with incomplete or additional fields.

        ``since`` (epoch seconds) keeps only events at or after that time; ``limit`` then caps what remains.
        """
        return JSONResponse(runtime().store.events(limit, mode=mode, since=since))

    @application.get("/api/settings", response_model=Settings)
    async def settings():
        return runtime().engine.settings.model_dump()

    @application.patch("/api/settings", response_model=Settings, responses=SETTINGS_RESPONSES)
    async def patch_settings(request: Request, changes: dict[str, object]):
        guard_settings(request, changes, runtime().engine.settings)
        return runtime().engine.patch_settings(changes, time.time()).model_dump()

    @application.post("/api/control", response_model=EngineState | SessionEndedResponse)
    async def control(data: ControlRequest):
        result = runtime().engine.control(data.action, time.time())
        await runtime().process_events()
        return result

    @application.post("/api/demo", response_model=EngineState, dependencies=[Depends(lock_guard("POST /api/demo"))], responses=LOCKED_RESPONSE)
    async def demo(data: DemoRequest):
        return runtime().engine.set_scenario(data.scenario, time.time())

    @application.post("/api/demo/vision-source", response_model=EngineState, dependencies=[Depends(lock_guard("POST /api/demo/vision-source"))], responses=LOCKED_RESPONSE)
    async def vision_source(data: VisionSourceRequest):
        if runtime().engine.mode != "demo":
            raise HTTPException(409, "PC camera demo requires demo mode")
        async with runtime().vision_controls:
            if data.source == "simulated":
                await runtime().vision_input.cancel()
                await asyncio.to_thread(runtime().stop_vision)
            result = runtime().engine.set_vision_source(data.source, time.time())
            await runtime().process_events()
            return result

    @application.post("/api/mode", response_model=EngineState, responses=LOCKED_RESPONSE)
    async def mode_change(data: ModeRequest, request: Request):
        if data.mode != runtime().engine.mode:  # asking for the mode already in use changes nothing
            check_lock(request, "POST /api/mode")
        return await runtime().switch_mode(data.mode)

    @application.post("/api/sessions/{session_id}/summary", response_model=SummaryResponse)
    async def summary(session_id: str):
        try:
            pending = runtime().summary_tasks.get(session_id)
            if pending:
                await pending
            return await asyncio.to_thread(runtime().summary.generate, session_id, time.time())
        except SessionNotFound:
            raise HTTPException(404, "Session not found")

    @application.get("/api/metrics", response_model=ObservedMetrics)
    @application.get("/api/evaluation", response_model=ObservedMetrics, operation_id="evaluation")
    async def metrics():
        return runtime().engine.observed_metrics()

    @application.get("/api/export")
    async def export(kind: Literal["history", "sessions", "events"] = "history", minutes: float = Query(1440, ge=1, le=43200), mode: Literal["demo", "hardware"] | None = None):
        rows = runtime().store.history(time.time() - minutes * 60, mode=mode) if kind == "history" else runtime().store.sessions(1000, mode=mode) if kind == "sessions" else runtime().store.events(5000, mode=mode)
        output = io.StringIO(newline="")
        keys = list(dict.fromkeys(key for row in rows for key in row))
        writer = csv.DictWriter(output, fieldnames=keys)
        if keys:
            writer.writeheader()
            for row in rows:
                # Prevent spreadsheet formula execution in imported strings.
                writer.writerow({key: ("'" + value if isinstance(value, str) and value[:1] in {"=", "+", "-", "@"} else value) for key, value in row.items()})
        return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="focusguard-{kind}.csv"'})

    @application.websocket("/api/live")
    async def live(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        if origin and origin.rstrip("/").replace("https://", "").replace("http://", "") != websocket.headers.get("host"):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while True:
                await websocket.send_json(runtime().state())
                await asyncio.sleep(1)
        except (WebSocketDisconnect, RuntimeError):
            pass

    @application.websocket("/api/vision/pc-camera")
    async def pc_camera_frames(websocket: WebSocket):
        # WebSocket does not pass through HTTP mutation middleware. The browser
        # token travels in a protocol header, never a logged URL query string.
        origin = urlsplit(websocket.headers.get("origin", ""))
        expected_scheme = "https" if websocket.url.scheme == "wss" else "http"
        protocols = [part.strip() for part in websocket.headers.get("sec-websocket-protocol", "").split(",")]
        same_origin = (origin.scheme == expected_scheme and origin.netloc == websocket.headers.get("host")
                       and origin.path in {"", "/"} and not origin.query and not origin.fragment)
        if (not same_origin or websocket.headers.get("sec-fetch-site") == "cross-site"
                or len(protocols) != 2 or protocols[0] != "focusguard-pc"):
            await websocket.close(code=1008)
            return
        token = protocols[1]
        owner = runtime()
        async with owner.vision_controls:
            if not owner.vision_input.attach(token):
                await websocket.close(code=1008)
                return
            input_session = owner.vision.session_identity()
        try:
            await websocket.accept(subprotocol="focusguard-pc")
            while owner.vision_input.owns(token):
                message = await asyncio.wait_for(websocket.receive(), timeout=owner.vision_input.IDLE_TIMEOUT)
                if message["type"] == "websocket.disconnect":
                    break
                if not owner.vision_input.owns(token):
                    break
                jpeg = message.get("bytes")
                if jpeg is None or not jpeg.startswith(b"\xff\xd8\xff"):
                    await websocket.close(code=1003, reason="Send one binary JPEG frame at a time")
                    break
                if len(jpeg) > 512 * 1024:
                    await websocket.close(code=1009, reason="Camera frame exceeds 512 KiB")
                    break
                inference_timeout = 45.0 if owner.vision.snapshot()["status"] == "loading" else 8.0
                owner.vision_input.touch(inference_timeout + 2)
                # Await one complete inference before acknowledging it. The
                # client sends its next frame only after this ACK (backpressure).
                snapshot = await asyncio.to_thread(owner.vision.process_browser_frame, jpeg, timeout=inference_timeout,
                                                  expected_session=input_session)
                if not owner.vision_input.owns(token):
                    break
                owner.vision_input.touch()
                snapshot["inputMode"] = "pc_camera"
                await websocket.send_json(snapshot)
        except WebSocketDisconnect:
            pass
        except asyncio.TimeoutError:
            with suppress(WebSocketDisconnect, RuntimeError):
                await websocket.close(code=1001, reason="Camera input timed out")
        except (RuntimeError, ValueError, OSError) as exc:
            if owner.vision_input.owns(token):
                log.warning("PC camera frame processing stopped error=%s", type(exc).__name__)
                with suppress(WebSocketDisconnect, RuntimeError):
                    snapshot = owner.vision_input.snapshot()
                    snapshot.update(status="error", error=str(exc), message="PC camera stopped; restoring the backend camera.")
                    await websocket.send_json(snapshot)
                    await websocket.close(code=1011, reason="Camera processing stopped")
        finally:
            # Shield device handoff from the disconnected ASGI session's cancel
            # scope. Otherwise a camera can remain between browser/native modes.
            with CancelScope(shield=True):
                async with owner.vision_controls:
                    if owner.vision_input.owns(token):
                        await owner.vision_input.restore(reason="PC camera connection closed")
                        await owner.process_events()
                with suppress(WebSocketDisconnect, RuntimeError, OSError):
                    await websocket.close(code=1000)

    if enabled:
        application.include_router(build_parentsense_router())

    frontend = Path(frontend_dir) if frontend_dir is not None else (
        configured_path("FOCUSGUARD_FRONTEND_DIST") or BACKEND_DIR.parent / "frontend" / "dist"
    )
    if (frontend / "index.html").is_file():
        application.mount("/", StaticFiles(directory=frontend, html=True), name="dashboard")
    else:
        @application.get("/", response_class=HTMLResponse, include_in_schema=False)
        async def frontend_not_built():
            return HTMLResponse(
                "<!doctype html><html lang='en'><meta charset='utf-8'>"
                "<title>FocusGuard: build the frontend</title>"
                "<body><h1>FocusGuard frontend needs a build</h1>"
                "<p>Use Node.js 24 LTS and run <code>npm ci</code> then "
                "<code>npm run build</code> in the <code>frontend</code> directory. "
                "Restart the API after building. To work on the frontend independently, "
                "start <code>npm run dev</code> in that directory.</p>"
                "<p>The API remains available at <a href='/docs'>/docs</a>.</p></body></html>",
                status_code=503,
            )
    return application


app = create_app()
