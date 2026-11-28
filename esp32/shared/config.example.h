#pragma once

// Copy this file to esp32/shared/config.h; keep credentials out of version control.
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define MQTT_HOST "192.168.1.10"
#define MQTT_PORT 1883
#define MQTT_USERNAME ""
#define MQTT_PASSWORD ""
#define NTP_SERVER "pool.ntp.org"

// ESP32 DevKit / esp32dev (Node B): ADC1 remains available while Wi-Fi is enabled.
// The chair is the separate Smart Chair project (github.com/Okumans/chair), not configured here.
#define PIR_PIN 27
#define SOUND_PIN 35
// Legacy relative RMS amplitude scale. Adjust to your microphone module.
#define SOUND_RMS_FULL_SCALE 450.0f
#define SOUND_QUIET_THRESHOLD 0.30f
#define SOUND_NOISY_THRESHOLD 0.65f
// Define both values to report an approximate dB reading from your reference meter.
// #define SOUND_REFERENCE_DB 60.0f
// #define SOUND_REFERENCE_RMS 32.0f
#define PUBLISH_INTERVAL_MS 1000
