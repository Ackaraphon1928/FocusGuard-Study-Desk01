# FocusGuard hardware and local deployment

The dashboard defaults to simulated telemetry. Camera capture, MediaPipe inference, calibration and posture rules now run in Python on the backend PC or Pi; React sends controls and displays derived results. Hardware mode combines camera metadata with actual MQTT observations. Wiring, sensing performance and camera FPS still require measurement on the team's hardware.

## Selected stack and hardware

- One **ESP32 DevKit / ESP32-WROOM-32** board (Node B) running Arduino via pinned PlatformIO `espressif32@6.10.0`.
- **Smart Chair** (separate project, [github.com/Okumans/chair](https://github.com/Okumans/chair); the backend installs its v1.0 `chair-mqtt` wheel): ESP32-C3 SuperMini with a two-wire digital seat-occupancy contact and an MPU6050, encrypted ESP-NOW to an ESP32-S3 gateway, UART to a Pi bridge, MQTT 5. Its wiring, firmware, protocol and bridge deployment are documented in that repository, not here. FocusGuard consumes it only through the `chair_mqtt` library; that adapter is not implemented yet. The former Node A (FSR divider, VL53L0X ToF, optional MPU-6050 over Wi-Fi MQTT) has been removed.
- Node B: **HC-SR501 PIR** and a **3.3 V analog microphone amplifier** with waveform output, such as MAX4466. A sound module with an envelope-only output needs a different amplitude calculation; RMS in this firmware expects an AC waveform around a DC bias.
- **Raspberry Pi 4/5, 64-bit Raspberry Pi OS Bookworm, Python 3.11**, USB camera or Pi CSI camera, BME280 and BH1750.
- A low-voltage LED lamp with a 3.3 V logic-compatible MOSFET driver, active buzzer with transistor driver, and optional low-voltage fan with MOSFET and flyback diode.
- **Mosquitto 2, FastAPI, SQLite, InfluxDB 2.7 and Grafana 11** hosted locally. SQLite retains sessions/settings during time-series outages. AWS Bedrock is an optional summary provider after the dashboard's aggregate-sharing setting is enabled.

This is a single-desk prototype. GPIO drivers are active-high. Software does not switch mains appliances. Lamp, fan and buzzer loads use their own suitably rated power supply and driver; connect driver and Pi grounds. Never power motors or a lamp directly from a GPIO pin. Keep all ESP32 ADC inputs at 0–3.3 V.

## Wiring

| Device | Signal | Connection |
|---|---|---|
| Node B PIR | OUT | ESP32 GPIO27 |
| Node B PIR | VCC / GND | Module-rated supply / common GND; verify OUT is 3.3 V |
| Node B analog microphone | OUT | ESP32 GPIO35 (ADC1) |
| Node B microphone | VCC / GND | 3.3 V / GND |
| Pi BME280 and BH1750 | SDA / SCL | BCM2 physical pin 3 / BCM3 physical pin 5 |
| Pi I2C sensors | VCC / GND | 3.3 V physical pin 1 / GND physical pin 6 |
| Lamp MOSFET driver | Gate/control | Pi BCM18 physical pin 12 |
| Fan MOSFET driver | Gate/control | Pi BCM23 physical pin 16 |
| Active buzzer driver | Control | Pi BCM24 physical pin 18 |

Use MOSFET gate resistors/pull-downs appropriate to the selected driver. I2C defaults: BME280 `0x76` (some boards use `0x77`), BH1750 `0x23` (or `0x5c`). Enable Pi I2C using `sudo raspi-config` and confirm sensor addresses using `i2cdetect -y 1`. The Pi user needs `gpio`, `i2c` and `video` group access.

No distance (ToF) hardware remains; distance readings are simulator-only. Mount the camera steadily. Front view requires the head and both shoulders; hips may remain hidden behind the desk. Side view needs a reliable shoulder/hip pair. Select `CAMERA_VIEW=front` or `side`, recalibrate after moving the camera and report the view during evaluation. Relative image geometry is not measured depth or spinal curvature.

## Start the complete local server

Install Docker with Compose, then from the repository root:

```sh
python infrastructure/setup.py
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml config --quiet
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up --build -d
```

Open the application at **http://localhost:8000**, Grafana at **http://localhost:3001**, and InfluxDB at **http://localhost:8086**. Grafana and InfluxDB usernames are `focusguard`; generated passwords and the Influx token are in the ignored `infrastructure/.env`. No fixed passwords are committed. The dashboard provisioned under Grafana's FocusGuard folder reads the `desk_conditions` measurement. Choose **demo** for simulated data or **hardware** for MQTT observations; they use separate tags.

The first run initializes persistent volumes. The setup script keeps existing credentials unchanged. Changing an initialization password in `.env` does not rotate an existing InfluxDB/Grafana volume's password. Use those applications' account settings for rotation. Stop without deleting history using:

```sh
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml down
```

The API defaults to demo mode. Switch to Hardware in the dashboard once devices are online, or set `FOCUSGUARD_MODE=hardware` in `infrastructure/.env` before starting. Physical actuator commands are produced only in hardware mode. Backend data lives at `/app/data/focusguard.sqlite3` in a named Docker volume; InfluxDB/Grafana have separate named volumes. Ports are bound to loopback by default. The anonymous MQTT default is usable for local development; it is not reachable from ESP32 boards until LAN access is configured below.

The model and Docker images require an initial download. After installation, core acquisition, rules, alerts, storage, dashboard and GPIO control run on the local network without an AI/cloud connection. Keep the API/rule service running on the Pi or local server for automatic actuation.

Use the native Raspberry Pi OS setup for Picamera2 and libcamera. Linux USB capture in a container requires explicit device passthrough such as `/dev/video0`, permissions and a validated container camera stack. For a Windows webcam, use the native PC camera setup. [PC camera guide](PC_CAMERA.md)

## Connect ESP32 boards

Install PlatformIO Core or the VS Code PlatformIO extension. Copy `esp32/shared/config.example.h` to `esp32/shared/config.h` and set the Wi-Fi SSID/password, server LAN address and each board's MQTT credentials. This ignored file is the only place firmware credentials belong. Build/upload Node B:

```powershell
pio run -d esp32/node_b
pio run -d esp32/node_b -t upload --upload-port COM6
```

Use the actual serial port on your system. ADC1 pins avoid ESP32 Wi-Fi contention with ADC2. PIR ignores motion during its initial 60-second stabilization period.

### Microphone reference calibration

1. Keep microphone gain fixed. Place the reference sound meter and Node B microphone close to one another and expose both to a steady sound level. Open the Node B serial monitor and check that `clipped` is false.
2. With both reference settings still commented out, record the median `rms_adc` across several publish intervals and the corresponding sound meter reading. Set `SOUND_REFERENCE_RMS` to that median and `SOUND_REFERENCE_DB` to the matching dB reading in Node B's `config.h`. Reflash the node.
3. Repeat at a second level and check the result against the meter. The firmware estimates dB using `reference dB + 20 × log10(current RMS / reference RMS)`. The estimate follows the microphone and reference setup. It has no frequency weighting or certification. An unconfigured, zero-signal, or clipped window leaves `noise_db` unavailable. `SOUND_RMS_FULL_SCALE` only affects the legacy `noise_level` used for fallback warnings.

Microphone samples stay on the ESP32. MQTT carries numeric levels.

### Smart Chair

Chair occupancy and movement come from the Smart Chair, not from FocusGuard firmware. Follow the Smart Chair repository's `README.md` and `docs/` to provision, flash and run the chair, its ESP32-S3 gateway and the Pi bridge (`python -m chair_mqtt.service`). Facts that matter to FocusGuard:

- Occupancy is a debounced digital seat contact reported as reliable events (`OCCUPIED`, `VACATED`, `STATE_SYNC`, `HEARTBEAT`), not a 1 Hz stream. A vacant chair deep-sleeps and can be silent for up to its heartbeat interval (900 s by default).
- Movement is raw MPU6050 accelerometer and gyroscope counts (±2 g, ±250 °/s), sampled at 25 Hz only while occupied and sent only while the chair is moving. There is no movement data for an empty chair.
- The chair has no wall clock; the Pi bridge records receipt times.
- FocusGuard must use `chair_mqtt.ChairClient` (installed by uv from the pinned release wheel) and must not subscribe to the chair's `smartchair/v1/...` topics directly. That adapter is not implemented yet, so hardware mode shows chair occupancy and movement as unavailable.

Node B firmware sends current readings once per second, retries Wi-Fi/MQTT with bounded exponential reconnect delays, and publishes retained online/offline status with MQTT Last Will. Sensor values are not retained. NTP gives UTC timestamps when available; unsynchronized devices send null timestamps and the backend uses receive time. Do not use those packets to claim a synchronized sensor-to-actuator latency measurement.

## Install the Raspberry Pi runtime

Use 64-bit Raspberry Pi OS Bookworm and its system Python 3.11 for the pinned camera stack. In Raspberry Pi Imager, choose the 64-bit Bookworm (Legacy) image. Install uv, then set the checkout path in each shell. The commands can run from any directory. [Raspberry Pi OS images](https://www.raspberrypi.com/software/operating-systems/) · [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

```bash
export FOCUSGUARD_DIR="$HOME/focusguard" # Replace with the absolute checkout path.
sudo apt update
sudo apt install python3-venv libgl1 libglib2.0-0 libportaudio2 i2c-tools
cp -n "$FOCUSGUARD_DIR/raspberry_pi/.env.example" "$FOCUSGUARD_DIR/raspberry_pi/.env"
cp -n "$FOCUSGUARD_DIR/backend/.env.example" "$FOCUSGUARD_DIR/backend/.env"
```

The gateway uses `raspberry_pi/.venv` and reads `raspberry_pi/.env`. The API uses `backend/.venv` and reads `backend/.env`. Edit the MQTT host and credentials separately for each process. Use the gateway account for the Pi and the backend account for the API if broker authentication is enabled. In the API configuration, set `FOCUSGUARD_MODE=hardware`, `MQTT_ENABLED=true` and `MQTT_HOST` to your broker's address. Choose a single owner for the physical camera using Option A or B below.

For a CSI camera, install Picamera2 with apt and create the camera owner's environment before its first sync. Use `camera_project=backend` for Option A or `camera_project=raspberry_pi` for Option B. If the camera owner's existing environment was created without system packages, recreate that environment with the same command. Set `CAMERA_BACKEND=picamera2` in the camera owner's `.env`. [Raspberry Pi Picamera2 manual](https://pip-assets.raspberrypi.com/categories/659-raspberry-pi-high-quality-camera/documents/RP-008156-DS-7-picamera2-manual.pdf)

```bash
sudo apt install python3-picamera2
camera_project=raspberry_pi
uv venv --python /usr/bin/python3 --system-site-packages "$FOCUSGUARD_DIR/$camera_project/.venv"
```

Use `CAMERA_BACKEND=opencv` for USB cameras. Frames are processed in Python memory. The direct backend can stream a local MJPEG debug preview when explicitly enabled.

The project pins Pi OS Bookworm 64-bit/Python 3.11 to `mediapipe==0.10.18`, NumPy `1.26.4` and OpenCV `4.10.0.84`; that MediaPipe release provides a [CPython 3.11 ARM64 wheel](https://pypi.org/project/mediapipe/0.10.18/#files). Desktop dependencies use MediaPipe `0.10.32`. Both use the [Tasks PoseLandmarker API](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and the shared `backend/vision/posture.py` classifier. Revalidate package/wheel compatibility before changing OS or Python versions.

Pi 5 has a [VideoCore VII GPU](https://www.raspberrypi.com/products/raspberry-pi-5/). Its presence does not establish that a particular Python MediaPipe package supports acceleration on that GPU. CPU is the default and the standalone gateway explicitly uses CPU. The direct backend accepts `VISION_DELEGATE=gpu` or `auto`, attempts initialization and logs CPU fallback when unavailable. Inspect the actual delegate and benchmark the target Pi; no Pi CPU/GPU throughput measurements are supplied.

The explicit model setup commands verify the versioned Lite `.task` model against SHA256 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a`. Each command uses its project's configured `POSE_MODEL` path. The gateway resolves relative paths in its `.env` from `raspberry_pi/`.

### Option A: API owns the Pi camera

This uses the same Python camera controls, calibration and diagnostics as the PC demo. Build or deploy `frontend/dist` using the frontend setup. Set `VISION_AUTOSTART=true`, `CAMERA_VIEW=front`, and `CAMERA_INDEX=0` in `backend/.env` for unattended capture. Set `CALIBRATION_FILE=data/calibration.json` to persist your upright baseline across restarts, then calibrate from the dashboard. Autostart applies in hardware mode. [Frontend setup](../frontend/README.md)

```bash
uv sync --project "$FOCUSGUARD_DIR/backend" --locked --python /usr/bin/python3 --no-dev --extra vision
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision python -m backend.vision.model --download
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Run sensors and actuators in a second terminal. Set `FOCUSGUARD_DIR` there as well:

```bash
uv sync --project "$FOCUSGUARD_DIR/raspberry_pi" --locked --python /usr/bin/python3
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked focusguard-pi --no-vision
```

The dashboard's debug preview is opt-in; normal status responses contain derived labels/geometry without image or landmark arrays. Stop capture to release the camera. See [Python camera controls](PC_CAMERA.md).

### Option B: gateway owns the Pi camera

Set `VISION_AUTOSTART=false` in `backend/.env`. Build or deploy `frontend/dist` as in Option A. Start the API in hardware mode with MQTT enabled, then run the Pi gateway to publish vision metadata:

```bash
# API terminal
uv sync --project "$FOCUSGUARD_DIR/backend" --locked --python /usr/bin/python3 --no-dev
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Gateway terminal
uv sync --project "$FOCUSGUARD_DIR/raspberry_pi" --locked --python /usr/bin/python3 --extra vision
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked focusguard-pi-download-model
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked --extra vision focusguard-pi --calibrate
```

Use `CAMERA_SOURCE=0` or `/dev/video0` in `raspberry_pi/.env` for USB, and set the intended `CAMERA_VIEW`. Add `--preview` when a local Pi display is available. This route uses the same posture classifier as Option A.

To open the dashboard on another computer while the Pi API stays on loopback, run `ssh -N -L 8000:127.0.0.1:8000 <user>@<pi-host>` on that computer, then open `http://127.0.0.1:8000` in its browser.

For gateway calibration, sit upright and stay still for at least 30 reliable observations spanning 1.2 seconds. Front view accepts reliable head/shoulder evidence with hidden hips. The numeric median baseline is saved in `raspberry_pi/calibration.json` with schema `focusguard.pose-calibration.v1` and the selected view. `--calibrate` replaces it deliberately; compatible saved calibration is otherwise restored. Old ear-based files or a different view trigger a warning and fresh calibration. Recalibrate after changing camera/person setup. The rules and confidence gates remain prototype engineering heuristics.

```bash
# Record numeric metadata for later manual ground-truth labeling.
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked --extra vision focusguard-pi --metrics-csv "$FOCUSGUARD_DIR/evaluation/capture.csv"
# Bring up one component at a time.
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked focusguard-pi --no-vision --no-actuators
uv run --project "$FOCUSGUARD_DIR/raspberry_pi" --locked --extra vision focusguard-pi --no-sensors --no-actuators --preview
```

Sensor read errors trigger independent retries. The gateway reports an unplugged camera as `vision_available=false, posture=UNKNOWN` and retries every two seconds. Missing required head/shoulder evidence and multiple people become UNKNOWN; hidden hips alone do not block Front tracking. Logs show posture, candidate, reason, people, reliability, calibration progress, FPS and inference milliseconds on transitions and about every two seconds. Numeric logs omit frames and landmarks. Short stable-label filtering precedes the backend's sustained-warning duration. Loss of a component leaves other components running and reports its failed health state.

GPIO commands require an ID, a timezone-aware `expires_at`, finite `lamp_percent` within 0–100, and boolean `fan`/`buzzer`. The Pi rejects retained, duplicate, malformed and expired commands. A beep lasts about 180 ms with a local five-second minimum gap. The backend refreshes commands every three seconds. If commands stop for ten seconds, all GPIO outputs switch off; shutdown also switches them off. An acknowledgement is published after GPIO application, so the UI and evaluation can distinguish a command from a hardware acknowledgement.

## MQTT topics

| Topic | Source | Metadata |
|---|---|---|
| `focusguard/nodeB/environment` | ESP32 B | noise_db, motion, noise_level, noise_state, PIR/sample diagnostics |
| `focusguard/gateway/environment` | Pi | temperature_c, humidity_percent, pressure_hpa, lux, sensor_status |
| `focusguard/gateway/vision` | Pi | person_detected, posture, confidence, fps, inference_ms, vision_available, calibration/ambiguity flags |
| `focusguard/actuator` | Local rule service | lamp_percent, fan, buzzer, command_id, expires_at |
| `focusguard/gateway/actuator_state` | Pi | applied outputs, command_id, watchdog state |
| `focusguard/system/event` | Local rule service | warning/session event metadata |
| `focusguard/config` | Local rule service | persisted dashboard rule thresholds; retained for subscribers |
| `focusguard/{nodeB,gateway}/status` | Devices | retained online/offline availability |

Commands are QoS 1 without retain; snapshots are current QoS 0 metadata; availability uses retained Last Will. Acknowledgements confirm GPIO software application, not a light meter's confirmation that a lamp actually emitted light. Document that distinction in the physical demonstration.

## Authenticated LAN setup

Keep ports local for software-only use. If you're using the bundled Mosquitto service, set `FOCUSGUARD_DIR` as above and run `python3 "$FOCUSGUARD_DIR/infrastructure/setup.py"` once. Before connecting real boards over LAN:

1. Create `infrastructure/secrets/` and a Mosquitto password file with users `gateway`, `nodeB`, `backend`. (The Smart Chair bridge uses its own MQTT 5 broker settings; see `docs/MQTT_BRIDGE_SERVICE.md` in the Smart Chair repository.) The supplied ACL restricts each publisher. Use Mosquitto's interactive password utility; passwords never appear in shell arguments:

   ```sh
   secrets_dir="$FOCUSGUARD_DIR/infrastructure/secrets"
   mkdir -p "$secrets_dir"
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd -c /secrets/mosquitto-passwords gateway
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd /secrets/mosquitto-passwords nodeB
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd /secrets/mosquitto-passwords backend
   ```

2. Set `MQTT_USERNAME=backend`, its password and `MQTT_BIND_ADDRESS=0.0.0.0` in ignored `infrastructure/.env`. Keep the API on loopback unless LAN browser access is needed. If exposing it for a classroom demo, set `API_BIND_ADDRESS=0.0.0.0` on the trusted demo LAN; the prototype API has no multi-user authentication.
3. Start the authenticated override:

   ```sh
   docker compose --env-file "$FOCUSGUARD_DIR/infrastructure/.env" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.yaml" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.auth.yaml" up --build -d
   ```

4. For the native uv deployment, use the same Compose command with `up -d mosquitto` to start just the broker. Set its `backend` account in `backend/.env` and its `gateway` account in `raspberry_pi/.env`. Set matching per-device credentials in ESP32 `config.h` and reflash. Permit inbound TCP1883 from the intended LAN devices. For a broker outside a trusted local network, configure TLS and use a TLS-capable firmware transport.

AWS Bedrock is optional: set `BEDROCK_MODEL_ID`, `AWS_REGION` and an AWS credential chain with permission to invoke that model. Docker can receive temporary AWS environment credentials from your local environment; do not commit them. Enable aggregate sharing in the dashboard and request a session summary. A local summary remains available if credentials, model access or internet fail. Raw imagery/audio is not part of the summary request.

## Verification and known boundaries

Use [the evaluation protocol](../evaluation/README.md) for posture labels, distance reference measurements, actual FPS and command-to-ack latency. Verify the full physical path by inducing a sustained pose violation, observing its event, seeing an actuator command and matching acknowledgement, and recording the buzzer/lamp response. Also test camera unplug/reconnect, covered light sensor, stationary user, out-of-range ToF, ambiguous second person, MQTT outage and unavailable AI.

The browser can demonstrate rules with simulated values or display native Python camera results. The frozen-landmark tuning regression matches 7/7 supplied screenshots. A separate native CPU pipeline probe matches 6/7, abstaining on extreme SLOUCH1 because newly extracted required evidence is cropped or unreliable. Live-camera accuracy, Pi throughput, physical actuation, and microphone and gyroscope accuracy require validation on the assembled desk. Thresholds and score weights remain prototype heuristics. [Tuning evidence](../evaluation/pc_dataset.md)

## Primary implementation references

- [Google MediaPipe Tasks Pose Landmarker Python guide](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and [official MediaPipe 0.10.18 release files](https://pypi.org/project/mediapipe/0.10.18/#files).
- [Adafruit BME280 driver](https://docs.circuitpython.org/projects/bme280/en/latest/) and [BH1750 driver](https://docs.circuitpython.org/projects/bh1750/en/latest/).
- [Adafruit VL53L0X Arduino library](https://github.com/adafruit/Adafruit_VL53L0X), [PubSubClient](https://github.com/knolleary/pubsubclient), [PlatformIO ESP32 platform](https://registry.platformio.org/platforms/platformio/espressif32).
- [Paho MQTT client API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html), [GPIO Zero output devices](https://gpiozero.readthedocs.io/en/stable/api_output.html), [InfluxDB Docker Compose setup](https://docs.influxdata.com/influxdb/v2/install/use-docker-compose/).
