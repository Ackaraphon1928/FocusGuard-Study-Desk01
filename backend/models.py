"""Strict pydantic models and typed records shared by the decision engine."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import ClassVar, Literal, NotRequired
from typing_extensions import TypedDict

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator, with_config

# A decoded JSON object as it crosses a wire boundary, before validation narrows it.
JsonObject = dict[str, object]

# A validated sensor or diagnostic value.
Scalar = float | bool | str | None

PostureLabel = Literal["GOOD", "SLOUCH", "LEAN_FORWARD", "LEAN_LEFT_RIGHT", "NO_PERSON", "UNKNOWN"]
TrackerState = Literal["IDLE", "TRACKING", "SETTLING", "CENTERED", "LOST"]
# What the student is doing at the desk, as judged by a ParentSense check (contracts ActivityLabel).
ActivityName = Literal["WRITING", "READING", "SCREEN_WORK", "PHONE_IN_USE", "HEAD_DOWN", "OTHER", "UNCLEAR"]
VisionSource = Literal["simulated", "pc_camera", "hardware_camera"]
VisionInput = Literal["python_backend", "pc_camera"]
Mode = Literal["demo", "hardware"]
VISION_SOURCES: frozenset[VisionSource] = frozenset({"simulated", "pc_camera", "hardware_camera"})
GYRO_AXES = ("gyro_x", "gyro_y", "gyro_z")
ACCEL_AXES = ("accel_x", "accel_y", "accel_z")
ACCEL_FIELDS = ("accel_x", "accel_y", "accel_z", "accel_dyn_g")
MOVEMENT_FIELDS = (*GYRO_AXES, *ACCEL_FIELDS)


def iso(timestamp: float) -> str:
    """Format epoch seconds as an ISO 8601 UTC string ending in ``Z``."""
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


class StrictModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(
        extra="forbid", strict=True, frozen=True
    )


class FiniteModel(StrictModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(allow_inf_nan=False)


def describe(error: ValidationError) -> str:
    """Flatten a pydantic error into one readable ``field: problem`` message."""
    return "; ".join(
        ".".join(str(part) for part in item["loc"]) + ": " + item["msg"]
        if item["loc"] else item["msg"]
        for item in error.errors(include_url=False)
    )


# --- Settings ----------------------------------------------------------------


class ScoreWeights(FiniteModel):
    noise: float = Field(ge=0, le=1)
    temperature: float = Field(ge=0, le=1)
    humidity: float = Field(ge=0, le=1)
    posture: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _sum_is_one(self) -> "ScoreWeights":
        if abs(self.noise + self.temperature + self.humidity + self.posture - 1.0) > 0.001:
            raise ValueError("Score weights must be between 0 and 1 and sum to 1")
        return self


class _SettingsFields(FiniteModel):
    """Every setting with its own range; the cross-field rule lives in Settings."""

    posture_warning_seconds: float = Field(default=30.0, ge=1, le=600)
    lean_warning_seconds: float = Field(default=180.0, ge=1, le=1800)
    noise_warning_seconds: float = Field(default=10.0, ge=1, le=600)
    environment_warning_seconds: float = Field(default=120.0, ge=1, le=1800)
    warm_warning_c: float = Field(default=30.0, ge=15, le=50)
    warning_cooldown_seconds: float = Field(default=60.0, ge=1, le=3600)
    break_interval_minutes: float = Field(default=45.0, ge=0.1, le=180)
    eye_break_interval_minutes: float = Field(default=20.0, ge=0.1, le=120)
    break_duration_seconds: float = Field(default=120.0, ge=5, le=1800)
    occupancy_pause_seconds: float = Field(default=15.0, ge=1, le=300)
    occupancy_end_minutes: float = Field(default=15.0, ge=0.5, le=240)
    sensor_stale_seconds: float = Field(default=15.0, ge=2, le=300)
    # Provisional: the I2S microphone has not been re-baselined in dBFS yet.
    noise_warning_dbfs: float = Field(default=-20.0, ge=-90, le=0)
    # Level at or below which the noise score is full; must stay under the warning level.
    quiet_dbfs: float = Field(default=-50.0, ge=-90, le=0)
    confidence_min: float = Field(default=0.6, ge=0.1, le=1)
    auto_session: bool = True
    adaptive_reminders: bool = True
    buzzer_enabled: bool = True
    cloud_ai_consent: bool = False
    weights: ScoreWeights = ScoreWeights(noise=0.30, temperature=0.20, humidity=0.15, posture=0.35)


class Settings(_SettingsFields):
    # Defaults are accepted as input, but serialized settings always include
    # every field. Keep the response schema honest for generated clients.
    model_config: ClassVar[ConfigDict] = ConfigDict(json_schema_serialization_defaults_required=True)

    @model_validator(mode="after")
    def _quiet_below_warning(self) -> "Settings":
        if self.quiet_dbfs >= self.noise_warning_dbfs:
            raise ValueError("quiet_dbfs must be below noise_warning_dbfs")
        return self

    @classmethod
    def load(cls, saved: JsonObject) -> "Settings":
        """Rebuild settings from a stored object, tolerating older databases.

        Unknown keys are dropped and each value that no longer validates falls
        back to its default, independently of the others.
        """
        accepted: JsonObject = {}
        for key, value in saved.items():
            if key not in cls.model_fields:
                continue
            # Each key is checked against its own constraints only; the
            # cross-field rule is applied once below, so key order is irrelevant.
            try:
                accepted[key] = getattr(_SettingsFields.model_validate({key: value}), key)
            except ValidationError:
                continue
        warning = accepted.get("noise_warning_dbfs", cls.model_fields["noise_warning_dbfs"].default)
        quiet = accepted.get("quiet_dbfs", cls.model_fields["quiet_dbfs"].default)
        if isinstance(warning, float) and isinstance(quiet, float) and quiet >= warning:
            # Older databases allowed a warning level at or below the new quiet
            # default: keep the saved warning level and move the quiet level under it.
            if warning > -90.0:
                accepted["quiet_dbfs"] = max(-90.0, warning - 30.0)
            else:
                accepted.pop("noise_warning_dbfs", None)
                accepted.pop("quiet_dbfs", None)
        return cls.model_validate(accepted)


# --- Per-source payloads -----------------------------------------------------


class SourcePayload(FiniteModel):
    """Fields every source may carry besides its own sensor values."""

    device_id: str | None = None
    timestamp: str | None = None
    sequence: int | None = None


class VisionPayload(SourcePayload):
    person_detected: bool | None = None
    posture: PostureLabel | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    fps: float | None = Field(default=None, ge=0, le=240)
    vision_available: bool | None = None
    lux_estimate: float | None = Field(default=None, ge=0, le=100000)
    # Diagnostics are kept apart from sensor values.
    calibrating: bool | None = None
    ambiguous_people: bool | None = None
    inference_ms: float | None = Field(default=None, ge=0, le=60000)
    camera_moving: bool | None = None
    tracker_state: TrackerState | None = None


class EnvironmentPayload(SourcePayload):
    temperature_c: float | None = Field(default=None, ge=-40, le=85)
    humidity_percent: float | None = Field(default=None, ge=0, le=100)


class AudioPayload(SourcePayload):
    noise_dbfs: float | None = Field(default=None, ge=-200, le=0)


class ChairOccupancyPayload(SourcePayload):
    occupied: Literal[0, 1] | None = None
    imu_available: bool | None = None

    @field_validator("occupied", mode="before")
    @classmethod
    def _integer_only(cls, value: object) -> object:
        # Literal matching would also accept True and 0.0.
        if value is not None and type(value) is not int:
            raise ValueError("occupied must be the integer 0 or 1")
        return value


class ChairMovementPayload(SourcePayload):
    gyro_x: float | None = Field(default=None, ge=-2000, le=2000)
    gyro_y: float | None = Field(default=None, ge=-2000, le=2000)
    gyro_z: float | None = Field(default=None, ge=-2000, le=2000)
    accel_x: float | None = Field(default=None, ge=-16, le=16)
    accel_y: float | None = Field(default=None, ge=-16, le=16)
    accel_z: float | None = Field(default=None, ge=-16, le=16)
    accel_dyn_g: float | None = Field(default=None, ge=0, le=16)


class ActivityPayload(SourcePayload):
    """A ParentSense activity verdict kept as one expiring source (never an image)."""

    activity: ActivityName | None = None
    activity_confidence: float | None = Field(default=None, ge=0, le=1)
    activity_tier: Literal[1, 2, 3] | None = None
    activity_check_id: str | None = Field(default=None, max_length=64)
    phone_parked: bool | None = None


VISION_SOURCE = "vision"
ACTIVITY_SOURCE = "activity"
ENVIRONMENT_SOURCE = "pi_environment"
AUDIO_SOURCE = "pi_audio"
CHAIR_SOURCE = "smartchair"
CHAIR_MOVEMENT_SOURCE = "smartchair_movement"

_ENVELOPE = frozenset(SourcePayload.model_fields)


@dataclass(frozen=True)
class SourceSpec:
    device_id: str
    name: str
    payload: type[SourcePayload]
    sensor_fields: frozenset[str]
    diagnostic_fields: frozenset[str] = frozenset()

    @property
    def fields(self) -> frozenset[str]:
        return self.sensor_fields | self.diagnostic_fields


def _spec(device_id: str, name: str, payload: type[SourcePayload],
          diagnostics: frozenset[str] = frozenset()) -> SourceSpec:
    own = frozenset(payload.model_fields) - _ENVELOPE - diagnostics
    return SourceSpec(device_id, name, payload, own, diagnostics)


SOURCES: dict[str, SourceSpec] = {
    VISION_SOURCE: _spec("vision", "Local pose camera", VisionPayload, frozenset(
        {"calibrating", "ambiguous_people", "inference_ms", "camera_moving", "tracker_state"})),
    ENVIRONMENT_SOURCE: _spec("dht11", "Pi DHT11", EnvironmentPayload),
    AUDIO_SOURCE: _spec("microphone", "Pi I2S microphone", AudioPayload),
    CHAIR_SOURCE: _spec("chair", "Smart Chair", ChairOccupancyPayload, frozenset({"imu_available"})),
    CHAIR_MOVEMENT_SOURCE: _spec("chair", "Smart Chair", ChairMovementPayload),
    ACTIVITY_SOURCE: _spec("activity", "Activity check", ActivityPayload),
}


@dataclass(frozen=True)
class SourceObservation:
    """The latest accepted snapshot of one source, with its own expiry."""

    data: dict[str, Scalar]
    seen: float
    captured: float
    valid_until: float | None
    diagnostics: dict[str, Scalar]


# --- Engine records ----------------------------------------------------------


class PartStatus(TypedDict):
    status: Literal["ok", "stand_in", "unavailable", "disabled"]
    error: str | None


class TrackingStatus(TypedDict):
    enabled: bool


class HardwareSnapshot(TypedDict):
    profile: str
    parts: dict[str, PartStatus]
    tracking: TrackingStatus


class SensorSnapshot(TypedDict):
    person_detected: bool | None
    posture: PostureLabel
    confidence: float | None
    fps: float | None
    vision_available: bool | None
    lux_estimate: float | None
    temperature_c: float | None
    humidity_percent: float | None
    noise_dbfs: float | None
    occupied: Literal[0, 1] | None
    gyro_x: float | None
    gyro_y: float | None
    gyro_z: float | None
    accel_x: float | None
    accel_y: float | None
    accel_z: float | None
    accel_dyn_g: float | None
    activity: str | None
    activity_confidence: float | None
    activity_tier: int | None
    activity_check_id: str | None
    phone_parked: bool | None


class ScoreResult(TypedDict):
    version: int
    total: float | None
    components: dict[str, float | None]
    weights: dict[str, float]
    contributions: dict[str, float | None]
    coverage_percent: float
    minimum_coverage_percent: int
    status: str


class EnvironmentCoverage(TypedDict):
    temperature: float | None
    humidity: float | None
    noise: float | None


class EnvironmentSummary(TypedDict):
    temperature_avg_c: float | None
    humidity_avg_pct: float | None
    noise_avg_dbfs: float | None
    noise_spike_count: int
    coverage: EnvironmentCoverage


class PostureRatios(TypedDict):
    GOOD: float | None
    SLOUCH: float | None
    LEAN_FORWARD: float | None
    LEAN_LEFT_RIGHT: float | None


class PostureSummary(TypedDict):
    valid_coverage: float | None
    ratio: PostureRatios
    posture_entropy: float | None
    no_person_seconds: float
    unknown_seconds: float


class MovementSummary(TypedDict):
    episode_count: int
    moving_seconds: float
    gyro_rms_deg_s: float | None
    accel_dyn_rms_g: float | None
    coverage: float | None


class QualitySummary(TypedDict):
    sensor_disagreement_ratio: float | None


class SciSummary(TypedDict):
    environmental: float | None
    ergonomic: float | None
    movement_break: float | None
    routine: float | None
    total: float | None


class SessionSummary(TypedDict):
    schema_version: int
    session_id: str
    window_start: str
    window_end: str
    mode: Mode
    vision_source: VisionSource | Literal["unknown"]
    occupied_seconds: float
    camera_fallback_seconds: float
    confirmed_break_seconds: float
    longest_sitting_seconds: float
    reportable: bool
    environment: EnvironmentSummary
    posture: PostureSummary
    movement: MovementSummary
    quality: QualitySummary
    sci: SciSummary


class SessionRecord(TypedDict):
    id: str
    started_at: str
    started_epoch: float
    state: str
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None
    elapsed_seconds: float
    sitting_seconds: float
    continuous_sitting_seconds: float
    longest_sitting_seconds: float
    screen_seconds: float
    breaks: int
    confirmed_break_seconds: float
    camera_fallback_seconds: float
    disagreement_seconds: float
    good_posture_seconds: float
    observed_posture_seconds: float
    score_integral: float
    score_seconds: float
    good_posture_percent: float | None
    average_score: float | None
    slouch_events: int
    noise_warning_seconds: float
    temperature_integral: float
    temperature_seconds: float
    summary: str | None
    pause_reason: str | None
    sample_count: int
    score_version: int
    score_coverage_integral: float
    average_score_coverage_percent: float | None
    last_present_epoch: float | None
    last_present_at: str | None
    reportable: bool
    # Set later in the session's life, persisted with it.
    ended_at: NotRequired[str]
    window_end: NotRequired[str]
    end_reason: NotRequired[str]
    duration_seconds: NotRequired[float]
    wall_seconds: NotRequired[float]
    average_temperature: NotRequired[float | None]
    break_started: NotRequired[float]
    summary_source: NotRequired[str]
    summary_generated_at: NotRequired[str]
    summary_note: NotRequired[str]
    structured_summary: NotRequired[SessionSummary]
    # Added to the copy returned by state() only.
    break_remaining_seconds: NotRequired[float]
    break_due_in_seconds: NotRequired[float]
    break_interval_effective_seconds: NotRequired[float]
    eye_break_due_in_seconds: NotRequired[float]


BeepPattern = Literal["warning", "gentle", "nudge", "enforcement"]


class EventMetadata(TypedDict, total=False):
    """Optional keyword metadata accepted by ``FocusGuardEngine.event``."""

    session_id: str | None
    scenario: str
    changed: list[str]
    restorative: bool
    source: str
    beep: bool
    beep_pattern: BeepPattern
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None


@with_config(ConfigDict(extra="allow"))
class EventRecord(TypedDict):
    id: str
    event_type: str
    severity: str
    message: str
    timestamp: str
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None
    session_id: NotRequired[str | None]
    scenario: NotRequired[str]
    changed: NotRequired[list[str]]
    restorative: NotRequired[bool]
    source: NotRequired[str]
    beep: NotRequired[bool]
    beep_pattern: NotRequired[BeepPattern]


class SamplePoint(TypedDict):
    timestamp: str
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None
    score: float | None
    score_version: int
    score_coverage_percent: float
    occupied: bool
    occupancy_input: Literal[0, 1] | None
    vision_confidence: float | None
    noise_dbfs: float | None
    temperature_c: float | None
    humidity_percent: float | None
    lux_estimate: float | None
    gyro_x: float | None
    gyro_y: float | None
    gyro_z: float | None
    accel_x: float | None
    accel_y: float | None
    accel_z: float | None
    accel_dyn_g: float | None
    posture: PostureLabel
    person_detected: bool | None
    vision_available: bool | None
    fps: float | None
    buzzer: bool
    session_active: bool
    session_seconds: float


class HistoryBucket(TypedDict):
    """One interval of stored samples. A field with no value in the interval is null, never 0."""

    start: float
    """Start of the interval, epoch seconds."""
    samples: int
    covered_seconds: float
    """Seconds the samples stand for (each until the next reading, at most 5 s)."""
    occupied_seconds: float
    occupied_share: float | None
    """Share of samples with a known occupancy that were occupied, 0 to 1."""
    posture_samples: int
    """Seated samples whose posture could be read (not UNKNOWN or NO_PERSON)."""
    good_posture_share: float | None
    """Share of those that were GOOD, 0 to 1."""
    score: float | None
    temperature_c: float | None
    humidity_percent: float | None
    score_coverage_percent: float | None
    fps: float | None
    noise_dbfs_max: float | None
    """The loudest reading in the interval (uncalibrated dBFS, 0 or below)."""
    gyro_x: float | None
    gyro_y: float | None
    gyro_z: float | None


class DeviceStatus(TypedDict):
    id: str
    name: str
    status: str
    last_seen: str | None
    simulated: bool
    source: NotRequired[str]


class RuleStatus(TypedDict):
    id: str
    active: bool
    elapsed_seconds: float
    threshold_seconds: float
    cooldown_remaining_seconds: float


class PrivacyState(TypedDict):
    video_upload: bool
    camera_frame_transport: str
    cloud_video_upload: bool
    audio_recording: bool
    cloud_ai_consent: bool
    stored_data: str


class HealthState(TypedDict):
    mqtt: str
    influxdb: str
    ai: str
    storage: str
    vision: str


class _StateBase(TypedDict):
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None
    vision_last_seen: str | None
    now: str
    running: bool
    scenario: str
    occupancy: str
    sensors: SensorSnapshot
    score: ScoreResult
    session: SessionRecord | None
    actuators: dict[str, bool]
    devices: list[DeviceStatus]
    events: list[EventRecord | JsonObject]
    settings: JsonObject
    rules: list[RuleStatus]
    privacy: PrivacyState


class EngineState(_StateBase):
    health: HealthState


class RuntimeHealthState(HealthState):
    """The engine's health plus the runtime-level gauges added by ``Runtime.state``."""

    service: str
    influx_pending: int
    influx_dropped: int
    chair: str


class RuntimeState(_StateBase):
    """``EngineState`` plus the runtime-owned sections of ``/api/state``."""

    health: RuntimeHealthState
    chair: JsonObject
    hardware: HardwareSnapshot
    vision_runtime: JsonObject


@with_config(ConfigDict(extra="allow"))
class ApiChairFact(TypedDict):
    type: str
    occupied: bool
    boot_id: str
    seq: int


@with_config(ConfigDict(extra="allow"))
class ApiChairSnapshot(TypedDict):
    status: str
    error: str | None
    hint: str | None
    connecting_since: float | None
    bridge_online: bool | None
    last_fact: ApiChairFact | None
    battery_mv: int | None
    health_flags: int | None
    imu_available: bool | None
    episode_open: bool
    occupancy_valid_until: float | None
    facts: int
    ignored_facts: int
    movement_batches: int
    movement_batches_lost: int
    command_errors: int


@with_config(ConfigDict(extra="allow"))
class ApiVisionRuntime(TypedDict):
    status: str
    delegate: str | None
    cameraIndex: int
    view: str
    previewEnabled: bool
    inputMode: VisionInput
    trackerState: TrackerState | None
    cameraMoving: bool


class ApiRuntimeState(TypedDict):
    """The complete HTTP response, including runtime-owned sections."""
    mode: Mode
    vision_source: VisionSource
    vision_input: VisionInput | None
    vision_last_seen: str | None
    now: str
    running: bool
    scenario: str
    occupancy: str
    sensors: SensorSnapshot
    score: ScoreResult
    session: SessionRecord | None
    actuators: dict[str, bool]
    devices: list[DeviceStatus]
    events: list[EventRecord | JsonObject]
    settings: Settings
    rules: list[RuleStatus]
    privacy: PrivacyState
    health: RuntimeHealthState
    chair: ApiChairSnapshot
    hardware: HardwareSnapshot
    vision_runtime: ApiVisionRuntime


class ApiCalibrationStatus(TypedDict):
    status: str
    frames: int
    required: int


class ApiVisionSubject(TypedDict):
    index: int | None
    ambiguous: bool
    detected: int
    reason: str


class ApiHeadBow(TypedDict):
    noseEarPitchRatio: float
    eyeEarPitchRatio: float
    mouthPitchRatio: float
    headRollDeg: float
    noseOffsetRatio: float
    eyeOffsetRatio: float
    mouthOffsetRatio: float
    eyeSpanRatio: float
    faceSpanRatio: float
    confidence: float


class ApiUpperBody(TypedDict):
    shoulderSpanRatio: float
    faceSpanRatio: float | None
    faceReference: str | None
    headHeightRatio: float
    headOffsetRatio: float
    headLevelRatio: float | None
    shoulderLevelRatio: float | None
    shoulderAngleDeg: float
    headRollDeg: float | None
    headPitchRatio: float | None
    facePitchRatio: float | None
    confidence: float
    neckDepthRatio: float | None
    neckHeightRatio3d: float | None
    neckInclinationDeg: float | None
    neckDepthSource: str | None


class ApiPoseGeometry(TypedDict):
    trackingMode: str
    upperBody: NotRequired[ApiUpperBody]
    headBow: NotRequired[ApiHeadBow]
    headHeightRatio: float | None
    headOffsetRatio: float | None
    torsoAngleDeg: float | None
    shoulderAngleDeg: float | None
    forwardRatio: float | None
    neckForwardRatio: float | None
    confidence: float
    forwardSource: str


class ApiPostureResult(TypedDict):
    posture: PostureLabel
    candidate: PostureLabel
    personDetected: bool
    confidence: float
    geometry: ApiPoseGeometry | None
    calibration: ApiCalibrationStatus
    reason: str
    subject: NotRequired[ApiVisionSubject]
    phoneDetected: NotRequired[bool | None]


class ApiPoseObservation(TypedDict):
    type: Literal["result"]
    result: ApiPostureResult
    landmarks: list[object]
    people: int
    fps: float
    inferenceMs: float
    width: int
    height: int


class VisionSnapshot(TypedDict):
    """Public camera status; the browser token appears only during activation."""

    status: Literal["idle", "loading", "running", "stopped", "error"]
    error: str | None
    message: str
    delegate: Literal["CPU", "GPU"] | None
    cameraIndex: int
    view: Literal["front", "side"]
    observation: ApiPoseObservation | None
    fps: float
    inferenceMs: float
    frames: int
    updatedAt: str | None
    previewEnabled: bool
    inputMode: VisionInput
    trackerState: TrackerState | None
    cameraMoving: bool
    browserToken: NotRequired[str]


class IngestionLatency(TypedDict):
    mean: float | None
    p95: float | None
    samples: int
    note: str


class ObservedMetrics(TypedDict):
    telemetry_messages: int
    invalid_messages: int
    observed_fps: float | None
    vision_source: VisionSource
    vision_input: VisionInput | None
    vision_confidence: float | None
    ingestion_latency_ms: IngestionLatency
    warning_counts: dict[str, int]
    posture_accuracy: None
    note: str
    mode: Mode


class SummaryResponse(TypedDict):
    session_id: str
    summary: str
    summary_source: str
    source: str
    cloud_sent: bool
    aggregates: dict[str, float | int | None]
    structured_summary: SessionSummary
    note: str


class SessionEndedResponse(TypedDict):
    session: SessionRecord
