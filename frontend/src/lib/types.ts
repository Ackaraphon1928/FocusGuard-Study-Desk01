export type DataMode = 'demo' | 'hardware';
export type VisionSource = 'simulated' | 'pc_camera' | 'hardware_camera';
export type VisionInput = 'python_backend' | 'pc_camera';
export type Posture = 'GOOD' | 'SLOUCH' | 'LEAN_FORWARD' | 'LEAN_LEFT_RIGHT' | 'NO_PERSON' | 'UNKNOWN';
export type Scenario = 'normal' | 'slouch' | 'lean_forward' | 'lean_side' | 'movement' | 'noisy' | 'hot' | 'away' | 'camera_offline' | 'occluded' | 'network_offline';
export type ControlAction = 'start' | 'pause' | 'resume' | 'end' | 'break' | 'finish_break';
export type ScoreComponent = 'noise' | 'temperature' | 'humidity' | 'posture';
export type OccupancyInput = 0 | 1 | null;

export interface StudyConditionScore {
  total: number | null;
  components: Record<ScoreComponent, number | null>;
  weights: Record<ScoreComponent, number>;
  contributions: Record<ScoreComponent, number | null>;
  coverage_percent: number;
  minimum_coverage_percent: number;
  version: number;
  status: 'EMPTY' | 'UNAVAILABLE' | 'GOOD' | 'FAIR' | 'NEEDS ATTENTION';
}

export interface Sensors {
  occupied: OccupancyInput;
  /** Uncalibrated I2S microphone level, dBFS (0 is digital full scale). Not dB SPL. */
  noise_dbfs: number | null;
  gyro_x: number | null;
  gyro_y: number | null;
  gyro_z: number | null;
  accel_x: number | null;
  accel_y: number | null;
  accel_z: number | null;
  accel_dyn_g: number | null;
  temperature_c: number | null;
  humidity_percent: number | null;
  person_detected: boolean | null;
  posture: Posture;
  confidence: number | null;
  fps: number | null;
  vision_available: boolean;
  /** Display-only light estimate from the camera, lux. Always an estimate. */
  lux_estimate: number | null;
}

export interface Settings {
  posture_warning_seconds: number;
  lean_warning_seconds: number;
  noise_warning_seconds: number;
  environment_warning_seconds: number;
  warm_warning_c: number;
  warning_cooldown_seconds: number;
  break_interval_minutes: number;
  eye_break_interval_minutes: number;
  break_duration_seconds: number;
  occupancy_pause_seconds: number;
  occupancy_end_minutes: number;
  sensor_stale_seconds: number;
  noise_warning_dbfs: number;
  quiet_dbfs: number;
  confidence_min: number;
  auto_session: boolean;
  adaptive_reminders: boolean;
  buzzer_enabled: boolean;
  cloud_ai_consent: boolean;
  weights: Record<ScoreComponent, number>;
}

/** The warning buzzer is the desk's only output; the rules engine drives it. */
export interface ActuatorState {
  buzzer: boolean;
}

export interface SessionSummary {
  schema_version: number;
  session_id: string;
  window_start: string;
  window_end: string;
  mode: DataMode;
  vision_source: VisionSource;
  occupied_seconds: number;
  camera_fallback_seconds: number;
  confirmed_break_seconds: number;
  longest_sitting_seconds: number;
  reportable: boolean;
  environment: {
    temperature_avg_c: number | null;
    humidity_avg_pct: number | null;
    noise_avg_dbfs: number | null;
    noise_spike_count: number;
    coverage: {
      temperature: number | null;
      humidity: number | null;
      noise: number | null;
    };
  };
  posture: {
    valid_coverage: number | null;
    ratio: {
      GOOD: number | null;
      SLOUCH: number | null;
      LEAN_FORWARD: number | null;
      LEAN_LEFT_RIGHT: number | null;
    };
    posture_entropy: number | null;
    no_person_seconds: number;
    unknown_seconds: number;
  };
  movement: {
    episode_count: number;
    moving_seconds: number;
    gyro_rms_deg_s: number | null;
    accel_dyn_rms_g: number | null;
    coverage: number | null;
  };
  quality: {
    sensor_disagreement_ratio: number | null;
  };
  sci: {
    environmental: number | null;
    ergonomic: number | null;
    movement_break: number | null;
    routine: number | null;
    total: number | null;
  };
}

export interface StudySession {
  id: string;
  started_at: string;
  started_epoch: number;
  ended_at?: string;
  window_end?: string;
  state: 'ACTIVE' | 'PAUSED' | 'BREAK' | 'ENDED';
  mode: DataMode;
  vision_source?: VisionSource;
  vision_input?: VisionInput | null;
  elapsed_seconds: number;
  sitting_seconds: number;
  continuous_sitting_seconds: number;
  longest_sitting_seconds?: number;
  screen_seconds: number;
  duration_seconds: number;
  wall_seconds?: number;
  breaks: number;
  confirmed_break_seconds?: number;
  camera_fallback_seconds?: number;
  disagreement_seconds?: number;
  good_posture_percent: number | null;
  good_posture_seconds?: number;
  observed_posture_seconds?: number;
  average_score: number | null;
  score_version?: number;
  average_score_coverage_percent?: number | null;
  score_integral?: number;
  score_seconds?: number;
  slouch_events: number;
  noise_warning_seconds: number;
  average_temperature: number | null;
  temperature_integral?: number;
  temperature_seconds?: number;
  sample_count: number;
  summary: string | null;
  summary_source?: 'local' | 'aws_bedrock';
  summary_note?: string;
  summary_generated_at?: string;
  structured_summary?: SessionSummary;
  last_present_at?: string | null;
  reportable?: boolean;
  pause_reason: string | null;
  end_reason?: string;
  break_remaining_seconds?: number;
  break_due_in_seconds?: number;
  break_interval_effective_seconds?: number;
  eye_break_due_in_seconds?: number;
}

export interface DeskEvent {
  id: string;
  event_type: string;
  severity: 'info' | 'warning' | 'critical';
  message: string;
  timestamp: string;
  mode: DataMode;
  vision_source?: VisionSource;
  vision_input?: VisionInput | null;
  session_id?: string;
  source?: string;
}

export interface Device {
  id: string;
  name: string;
  status: 'online' | 'offline';
  last_seen: string | null;
  simulated: boolean;
  source?: VisionSource;
}

export interface Rule {
  id: string;
  active: boolean;
  elapsed_seconds: number;
  threshold_seconds: number;
  cooldown_remaining_seconds: number;
}

export interface DeskState {
  mode: DataMode;
  vision_source: VisionSource;
  vision_input?: VisionInput | null;
  vision_last_seen: string | null;
  now: string;
  running: boolean;
  scenario: Scenario;
  occupancy: 'EMPTY' | 'USER_PRESENT' | 'TEMPORARILY_AWAY';
  sensors: Sensors;
  score: StudyConditionScore;
  session: StudySession | null;
  actuators: ActuatorState;
  devices: Device[];
  events: DeskEvent[];
  settings: Settings;
  rules: Rule[];
  privacy: {
    video_upload: boolean;
    cloud_video_upload?: boolean;
    camera_frame_transport?: 'browser_to_python' | 'backend_local';
    audio_recording: boolean;
    cloud_ai_consent: boolean;
    stored_data: string;
  };
  health: {
    mqtt: string;
    influxdb: string;
    ai: string;
    storage: string;
    vision: string;
    service?: string;
    influx_pending?: number;
    influx_dropped?: number;
    chair?: ChairStatus;
  };
  chair?: ChairSnapshot;
  hardware: HardwareSnapshot;
  /** Local vision runtime diagnostics (status, delegate, camera index, view, preview). */
  vision_runtime?: Record<string, unknown> & { trackerState?: TrackerState | null; cameraMoving?: boolean };
}

export type TrackerState = 'IDLE' | 'TRACKING' | 'SETTLING' | 'CENTERED' | 'LOST';

export type PartStatusValue = 'ok' | 'stand_in' | 'unavailable' | 'disabled';

export interface PartStatus { status: PartStatusValue; error: string | null }

/** Pi hardware parts the backend drives or reads; the camera is reported through the vision device. */
export interface HardwareSnapshot {
  profile: string;
  parts: Record<string, PartStatus>;
  tracking: { enabled: boolean };
}

export type ChairStatus = 'disabled' | 'misconfigured' | 'starting' | 'connecting' | 'connected' | 'bridge_offline' | 'unreachable' | 'error';

/** Smart Chair adapter diagnostics (backend/chair.py); values are as the chair reports them. */
export interface ChairSnapshot {
  status: ChairStatus;
  /** Why the adapter or its MQTT client failed, when known; never contains credentials. */
  error: string | null;
  /** A fixed configuration hint, e.g. a TLS setting that does not match the port. */
  hint: string | null;
  /** Epoch seconds since the adapter has been connecting, as of the backend's last tick. */
  connecting_since: number | null;
  bridge_online: boolean | null;
  last_fact: { type: string; occupied: boolean; boot_id: string; seq: number } | null;
  battery_mv: number | null;
  health_flags: number | null;
  occupancy_valid_until: number | null;
  facts: number;
  ignored_facts: number;
  movement_batches: number;
  movement_batches_lost: number;
  command_errors: number;
}

export interface HistoryPoint {
  timestamp: string;
  mode: DataMode;
  vision_source?: VisionSource;
  vision_input?: VisionInput | null;
  score: number | null;
  score_version?: number;
  score_coverage_percent?: number;
  occupancy_input?: OccupancyInput;
  noise_dbfs?: number | null;
  gyro_x?: number | null;
  gyro_y?: number | null;
  gyro_z?: number | null;
  accel_x?: number | null;
  accel_y?: number | null;
  accel_z?: number | null;
  accel_dyn_g?: number | null;
  temperature_c: number | null;
  humidity_percent: number | null;
  posture: Posture;
  person_detected: boolean | null;
  vision_available: boolean;
  occupied: boolean;
  fps: number | null;
  vision_confidence: number | null;
  buzzer: boolean;
  session_active: boolean;
  session_seconds: number;
}

export interface Metrics {
  mode: DataMode;
  vision_source?: VisionSource;
  vision_input?: VisionInput | null;
  telemetry_messages: number;
  invalid_messages: number;
  observed_fps: number | null;
  vision_confidence: number | null;
  ingestion_latency_ms: {mean: number | null; p95: number | null; samples: number; note: string};
  warning_counts: Record<string, number>;
  posture_accuracy: number | null;
  note: string;
}

export interface SummaryResult {
  session_id: string;
  summary: string;
  summary_source: 'local' | 'aws_bedrock';
  source: 'local' | 'aws_bedrock';
  cloud_sent: boolean;
  aggregates: Record<string, number | null>;
  note: string;
}
