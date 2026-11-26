#pragma once

#include <Wire.h>

// MPU-6000/MPU-6050 Register Map, InvenSense RM-MPU-6000A-00.
class Mpu6050Gyro {
  static constexpr uint8_t kIdentity = 0x75;
  static constexpr uint8_t kPowerManagement = 0x6B;
  static constexpr uint8_t kConfig = 0x1A;
  static constexpr uint8_t kGyroConfig = 0x1B;
  static constexpr uint8_t kGyroXHigh = 0x43;
  static constexpr float kLsbPerDegreePerSecond = 131.0f;

  const uint8_t address;

  bool readRegisters(uint8_t first, uint8_t *values, size_t count) const {
    Wire.beginTransmission(address);
    Wire.write(first);
    if (Wire.endTransmission(false) != 0 || Wire.requestFrom(address, count, true) != count) {
      return false;
    }
    for (size_t i = 0; i < count; ++i) values[i] = Wire.read();
    return true;
  }

  bool writeRegister(uint8_t reg, uint8_t value) const {
    Wire.beginTransmission(address);
    Wire.write(reg);
    Wire.write(value);
    return Wire.endTransmission() == 0;
  }

  static float degreesPerSecond(uint8_t high, uint8_t low) {
    const uint16_t combined = (static_cast<uint16_t>(high) << 8) | low;
    const int32_t signedValue = (combined & 0x8000) ? combined - 65536L : combined;
    return signedValue / kLsbPerDegreePerSecond;
  }

public:
  struct Rotation {
    float x;
    float y;
    float z;
  };

  explicit Mpu6050Gyro(uint8_t address) : address(address) {}

  bool begin() const {
    uint8_t identity;
    return readRegisters(kIdentity, &identity, 1) && identity == 0x68
      && writeRegister(kPowerManagement, 0x01)  // Wake, with the X gyro PLL as clock.
      && writeRegister(kConfig, 0x04)          // Gyro low-pass bandwidth ~20 Hz.
      && writeRegister(kGyroConfig, 0x00);     // ±250 degrees per second.
  }

  bool read(Rotation &rotation) const {
    uint8_t raw[6];
    if (!readRegisters(kGyroXHigh, raw, sizeof(raw))) return false;
    rotation = {degreesPerSecond(raw[0], raw[1]), degreesPerSecond(raw[2], raw[3]),
                degreesPerSecond(raw[4], raw[5])};
    return true;
  }
};
