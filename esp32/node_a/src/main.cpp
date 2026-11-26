#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <Adafruit_VL53L0X.h>
#include "network.h"

#if defined(ENABLE_MPU6050_GYRO) && ENABLE_MPU6050_GYRO
#include "mpu6050_gyro.h"

namespace {
Mpu6050Gyro gyro(MPU6050_ADDRESS);
bool gyroReady = false;
uint32_t gyroRetryAt = 0;
uint32_t gyroWokeAt = 0;
uint32_t gyroSampledAt = 0;
float gyroPeakSquared = -1.0f;
Mpu6050Gyro::Rotation gyroPeak{};

void sampleGyro(uint32_t now) {
  if (!gyroReady) {
    if (now - gyroRetryAt < 10000) return;
    gyroRetryAt = now;
    gyroReady = gyro.begin();
    gyroWokeAt = now;
    return;
  }
  if (now - gyroWokeAt < 100 || now - gyroSampledAt < 20) return;
  gyroSampledAt = now;
  Mpu6050Gyro::Rotation sample;
  if (!gyro.read(sample)) {
    gyroReady = false;
    gyroRetryAt = now;
    gyroPeakSquared = -1.0f;
    return;
  }
  const float squaredMagnitude = sample.x * sample.x + sample.y * sample.y + sample.z * sample.z;
  if (squaredMagnitude > gyroPeakSquared) {
    gyroPeak = sample;
    gyroPeakSquared = squaredMagnitude;
  }
}

void addGyroReading(JsonDocument &doc) {
  if (gyroPeakSquared >= 0.0f) {
    // Publish one real vector: the sample with the strongest rotation in this interval.
    doc["gyro_x"] = gyroPeak.x;
    doc["gyro_y"] = gyroPeak.y;
    doc["gyro_z"] = gyroPeak.z;
  } else {
    doc["gyro_x"] = nullptr;
    doc["gyro_y"] = nullptr;
    doc["gyro_z"] = nullptr;
  }
  gyroPeakSquared = -1.0f;
}
}  // namespace
#endif

DeskNetwork network("nodeA");
Adafruit_VL53L0X tof;
bool tofReady = false;
bool occupied = false;
uint32_t publishedAt = 0;
uint32_t tofRetryAt = 0;

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);
  analogSetPinAttenuation(FSR_PIN, ADC_11db);
  pinMode(FSR_PIN, INPUT);
  Wire.begin(I2C_SDA, I2C_SCL);
  Wire.setTimeOut(100);
  tofReady = tof.begin();
#if defined(ENABLE_MPU6050_GYRO) && ENABLE_MPU6050_GYRO
  gyroReady = gyro.begin();
  gyroWokeAt = gyroRetryAt = millis();
#endif
  network.begin();
}

void loop() {
  network.loop();
  const uint32_t now = millis();
#if defined(ENABLE_MPU6050_GYRO) && ENABLE_MPU6050_GYRO
  sampleGyro(now);
#endif
  if (!tofReady && now - tofRetryAt >= 10000) {
    tofRetryAt = now;
    tofReady = tof.begin();
  }
  if (now - publishedAt < PUBLISH_INTERVAL_MS) { delay(2); return; }
  publishedAt = now;
  uint32_t sum = 0;
  for (int i = 0; i < 16; ++i) sum += analogRead(FSR_PIN);
  int pressure = sum / 16;
  if (pressure >= FSR_ON_THRESHOLD) occupied = true;
  if (pressure <= FSR_OFF_THRESHOLD) occupied = false;
  JsonDocument doc;
  doc["seat_pressure"] = pressure;
  doc["seat_occupied"] = occupied;
  doc["occupied"] = occupied ? 1 : 0;
  doc["distance_cm"] = nullptr;
  bool valid = false;
  if (tofReady) {
    VL53L0X_RangingMeasurementData_t reading;
    tof.rangingTest(&reading, false);
    valid = reading.RangeStatus == 0 && reading.RangeMilliMeter >= 30 && reading.RangeMilliMeter <= 2000;
    if (valid) doc["distance_cm"] = reading.RangeMilliMeter / 10.0;
    doc["tof_status"] = reading.RangeStatus;
    if (reading.RangeStatus == 255) tofReady = false;
  }
  doc["distance_valid"] = valid;
#if defined(ENABLE_MPU6050_GYRO) && ENABLE_MPU6050_GYRO
  addGyroReading(doc);
#endif
  network.publish("focusguard/nodeA/user", doc);
  Serial.printf("FSR=%d occupied=%d ToF valid=%d\n", pressure, occupied, valid);
}
