import type { ChairSnapshot, DeskState, HistoryPoint, Metrics } from '../lib/types';

// Deterministic synthetic fixtures for React interaction tests only.

/** The Smart Chair adapter as `backend/chair.py` reports it when CHAIR_ENABLED is off. */
export const chairFixture: ChairSnapshot = {
  status: 'disabled', bridge_online: null, last_fact: null, battery_mv: null, health_flags: null, occupancy_valid_until: null,
  imu_available: null, episode_open: false,
  error: null, hint: null, connecting_since: null,
  facts: 0, ignored_facts: 0, movement_batches: 0, movement_batches_lost: 0, command_errors: 0,
};

export const deskFixture = {
  "mode": "demo",
  "vision_source": "simulated",
  "vision_input": null,
  "vision_last_seen": "1970-01-01T00:16:43Z",
  "now": "1970-01-01T00:16:43Z",
  "running": true,
  "scenario": "normal",
  "occupancy": "USER_PRESENT",
  "sensors": {
    "occupied": 1,
    "noise_dbfs": -49.8,
    "gyro_x": 0.8,
    "gyro_y": -0.4,
    "gyro_z": 1.2,
    "accel_x": 0.012,
    "accel_y": -0.008,
    "accel_z": 0.004,
    "accel_dyn_g": 0.015,
    "temperature_c": 25.2,
    "humidity_percent": 52.1,
    "person_detected": true,
    "posture": "GOOD",
    "confidence": 0.94,
    "fps": 18.4,
    "vision_available": true,
    "lux_estimate": null,
    "activity": null,
    "activity_confidence": null,
    "activity_tier": null,
    "activity_check_id": null,
    "phone_parked": null
  },
  "score": {
    "total": 99.8,
    "components": {
      "noise": 99.3,
      "temperature": 100,
      "humidity": 100,
      "posture": 100
    },
    "weights": {
      "noise": 0.3,
      "temperature": 0.2,
      "humidity": 0.15,
      "posture": 0.35
    },
    "contributions": {
      "noise": 29.8,
      "temperature": 20,
      "humidity": 15,
      "posture": 35
    },
    "coverage_percent": 100,
    "minimum_coverage_percent": 50,
    "version": 2,
    "status": "GOOD"
  },
  "session": {
    "id": "2e19468b82bb",
    "started_at": "1970-01-01T00:16:40Z",
    "started_epoch": 1000,
    "state": "ACTIVE",
    "mode": "demo",
    "vision_source": "simulated",
    "vision_input": null,
    "camera_fallback_seconds": 0,
    "confirmed_break_seconds": 0,
    "disagreement_seconds": 0,
    "last_present_at": "1970-01-01T00:16:43Z",
    "last_present_epoch": 1003,
    "longest_sitting_seconds": 3,
    "reportable": false,
    "score_coverage_integral": 300,
    "elapsed_seconds": 3.0,
    "sitting_seconds": 3.0,
    "continuous_sitting_seconds": 3.0,
    "screen_seconds": 3.0,
    "breaks": 0,
    "good_posture_seconds": 3.0,
    "observed_posture_seconds": 3.0,
    "score_integral": 299.4,
    "score_seconds": 3.0,
    "good_posture_percent": 100.0,
    "average_score": 99.8,
    "score_version": 2,
    "average_score_coverage_percent": 100,
    "slouch_events": 0,
    "noise_warning_seconds": 0.0,
    "temperature_integral": 75.6,
    "temperature_seconds": 3.0,
    "summary": null,
    "pause_reason": null,
    "sample_count": 4,
    "duration_seconds": 3.0,
    "wall_seconds": 3,
    "average_temperature": 25.2,
    "break_remaining_seconds": 0,
    "break_due_in_seconds": 2697.0,
    "break_interval_effective_seconds": 2700.0,
    "eye_break_due_in_seconds": 1197.0
  },
  "actuators": {
    "buzzer": false,
  },
  "devices": [
    {
      "id": "chair",
      "name": "Smart Chair",
      "status": "online",
      "last_seen": "1970-01-01T00:16:43Z",
      "simulated": true
    },
    {
      "id": "dht11",
      "name": "Pi DHT11",
      "status": "online",
      "last_seen": "1970-01-01T00:16:43Z",
      "simulated": true
    },
    {
      "id": "microphone",
      "name": "Pi I2S microphone",
      "status": "online",
      "last_seen": "1970-01-01T00:16:43Z",
      "simulated": true
    },
    {
      "id": "vision",
      "name": "Local pose camera",
      "status": "online",
      "last_seen": "1970-01-01T00:16:43Z",
      "simulated": true
    }
  ],
  "events": [
    {
      "id": "afa7d323077747e581e697bbc77ca477",
      "event_type": "VISION_ONLINE",
      "severity": "info",
      "message": "Local pose metadata is available.",
      "timestamp": "1970-01-01T00:16:40Z",
      "mode": "demo",
      "vision_source": "simulated",
      "vision_input": null
    },
    {
      "id": "53895b467432463e9d09e0bd1c6bc386",
      "event_type": "SESSION_STARTED",
      "severity": "info",
      "message": "Study session started.",
      "timestamp": "1970-01-01T00:16:40Z",
      "mode": "demo",
      "vision_source": "simulated",
      "vision_input": null
    }
  ],
  "settings": {
    "posture_warning_seconds": 30.0,
    "lean_warning_seconds": 180.0,
    "noise_warning_seconds": 10.0,
    "environment_warning_seconds": 120.0,
    "warm_warning_c": 30.0,
    "warning_cooldown_seconds": 60.0,
    "break_interval_minutes": 45.0,
    "eye_break_interval_minutes": 20.0,
    "break_duration_seconds": 120.0,
    "occupancy_pause_seconds": 15.0,
    "occupancy_end_minutes": 15.0,
    "sensor_stale_seconds": 15.0,
    "noise_warning_dbfs": -20,
    "quiet_dbfs": -50,
    "confidence_min": 0.6,
    "auto_session": true,
    "adaptive_reminders": true,
    "buzzer_enabled": true,
    "cloud_ai_consent": false,
    "weights": {
      "noise": 0.3,
      "temperature": 0.2,
      "humidity": 0.15,
      "posture": 0.35
    }
  },
  "rules": [
    {
      "id": "POSTURE_WARNING",
      "active": false,
      "elapsed_seconds": 0.0,
      "threshold_seconds": 30.0,
      "cooldown_remaining_seconds": 0
    },
    {
      "id": "NOISE_WARNING",
      "active": false,
      "elapsed_seconds": 0.0,
      "threshold_seconds": 10.0,
      "cooldown_remaining_seconds": 0
    },
    {
      "id": "BREAK_REMINDER",
      "active": false,
      "elapsed_seconds": 0.0,
      "threshold_seconds": 0,
      "cooldown_remaining_seconds": 0
    },
    {
      "id": "EYE_BREAK_REMINDER",
      "active": false,
      "elapsed_seconds": 0.0,
      "threshold_seconds": 0,
      "cooldown_remaining_seconds": 0
    }
  ],
  "privacy": {
    "video_upload": false,
    "cloud_video_upload": false,
    "camera_frame_transport": "backend_local",
    "audio_recording": false,
    "cloud_ai_consent": false,
    "stored_data": "Derived sensor metadata and aggregate session statistics only"
  },
  "health": {
    "mqtt": "demo",
    "influxdb": "not_configured",
    "ai": "consent_required",
    "storage": "local_sqlite",
    "vision": "online",
    "service": "running",
    "influx_pending": 0,
    "influx_dropped": 0,
    "chair": "disabled"
  },
  "chair": chairFixture,
  "vision_runtime": { "status": "idle", "delegate": null, "cameraIndex": 0, "view": "front", "previewEnabled": false,
    "inputMode": "python_backend", "trackerState": null, "cameraMoving": false },
  "hardware": {
    "profile": "none",
    "parts": {
      "servo": { "status": "stand_in", "error": null },
      "buzzer": { "status": "stand_in", "error": null },
      "dht11": { "status": "stand_in", "error": null },
      "mic": { "status": "stand_in", "error": null }
    },
    "tracking": { "enabled": false }
  }
} satisfies DeskState;

export function makeDesk(overrides: Partial<DeskState> = {}): DeskState { return { ...structuredClone(deskFixture), ...overrides }; }

export const historyFixture: HistoryPoint[] = [
  {
    "timestamp": "1970-01-01T00:16:40Z",
    "mode": "demo",
    "vision_source": "simulated",
    "vision_input": null,
    "lux_estimate": null,
    "score": 99.8,
    "score_version": 2,
    "score_coverage_percent": 100,
    "occupancy_input": 1,
    "noise_dbfs": -49.8,
    "gyro_x": 0.8,
    "gyro_y": -0.4,
    "gyro_z": 1.2,
    "accel_x": 0.012,
    "accel_y": -0.008,
    "accel_z": 0.004,
    "accel_dyn_g": 0.015,
    "occupied": true,
    "vision_confidence": 0.94,
    "temperature_c": 25.2,
    "humidity_percent": 52.0,
    "posture": "GOOD",
    "person_detected": true,
    "vision_available": true,
    "fps": 18.4,
    "buzzer": false,
    "session_active": true,
    "session_seconds": 0.0
  },
  {
    "timestamp": "1970-01-01T00:16:41Z",
    "mode": "demo",
    "vision_source": "simulated",
    "vision_input": null,
    "lux_estimate": null,
    "score": 99.8,
    "score_version": 2,
    "score_coverage_percent": 100,
    "occupancy_input": 1,
    "noise_dbfs": -49.8,
    "gyro_x": 0.8,
    "gyro_y": -0.4,
    "gyro_z": 1.2,
    "accel_x": 0.012,
    "accel_y": -0.008,
    "accel_z": 0.004,
    "accel_dyn_g": 0.015,
    "occupied": true,
    "vision_confidence": 0.94,
    "temperature_c": 25.2,
    "humidity_percent": 52.0,
    "posture": "GOOD",
    "person_detected": true,
    "vision_available": true,
    "fps": 18.4,
    "buzzer": false,
    "session_active": true,
    "session_seconds": 1.0
  },
  {
    "timestamp": "1970-01-01T00:16:42Z",
    "mode": "demo",
    "vision_source": "simulated",
    "vision_input": null,
    "lux_estimate": null,
    "score": 99.8,
    "score_version": 2,
    "score_coverage_percent": 100,
    "occupancy_input": 1,
    "noise_dbfs": -49.8,
    "gyro_x": 0.8,
    "gyro_y": -0.4,
    "gyro_z": 1.2,
    "accel_x": 0.012,
    "accel_y": -0.008,
    "accel_z": 0.004,
    "accel_dyn_g": 0.015,
    "occupied": true,
    "vision_confidence": 0.94,
    "temperature_c": 25.2,
    "humidity_percent": 52.0,
    "posture": "GOOD",
    "person_detected": true,
    "vision_available": true,
    "fps": 18.4,
    "buzzer": false,
    "session_active": true,
    "session_seconds": 2.0
  },
  {
    "timestamp": "1970-01-01T00:16:43Z",
    "mode": "demo",
    "vision_source": "simulated",
    "vision_input": null,
    "lux_estimate": null,
    "score": 99.8,
    "score_version": 2,
    "score_coverage_percent": 100,
    "occupancy_input": 1,
    "noise_dbfs": -49.8,
    "gyro_x": 0.8,
    "gyro_y": -0.4,
    "gyro_z": 1.2,
    "accel_x": 0.012,
    "accel_y": -0.008,
    "accel_z": 0.004,
    "accel_dyn_g": 0.015,
    "occupied": true,
    "vision_confidence": 0.94,
    "temperature_c": 25.2,
    "humidity_percent": 52.1,
    "posture": "GOOD",
    "person_detected": true,
    "vision_available": true,
    "fps": 18.4,
    "buzzer": false,
    "session_active": true,
    "session_seconds": 3.0
  }
];

export const metricsFixture: Metrics = {
  "vision_source": "simulated",
  "vision_input": null,
  "telemetry_messages": 16,
  "invalid_messages": 0,
  "observed_fps": 18.4,
  "vision_confidence": 0.94,
  "ingestion_latency_ms": {
    "mean": null,
    "p95": null,
    "samples": 0,
    "note": "Measured only for sources that send an ISO timestamp (in-process sources send none); synchronized clocks required. Simulator has no measured hardware latency."
  },
  "warning_counts": {},
  "posture_accuracy": null,
  "note": "Accuracy and MAE require labeled ground truth; no benchmark values are fabricated.",
  "mode": "demo"
};
