# FocusGuard hardware and local deployment

The dashboard defaults to simulated telemetry. Camera capture, MediaPipe inference, calibration and posture rules now run in Python on the backend PC or Pi; React sends controls and displays derived results. Hardware mode combines camera metadata with actual MQTT observations. Wiring, sensing performance and camera FPS still require measurement on the team's hardware.

## Selected stack and hardware

- **Smart Chair** (separate project, [github.com/Okumans/chair](https://github.com/Okumans/chair); the backend installs its v1.1 `chair-mqtt` wheel): ESP32-C3 SuperMini with a two-wire digital seat-occupancy contact and an MPU6050, encrypted ESP-NOW to an ESP32-S3 gateway, UART to a Pi bridge, MQTT 5. Its wiring, firmware, protocol and bridge deployment are documented in that repository, not here. FocusGuard consumes it only through the `chair_mqtt` library (`backend/chair.py`). The former Node A (FSR divider, VL53L0X ToF, optional MPU-6050 over Wi-Fi MQTT) has been removed.
- **Raspberry Pi 4/5, 64-bit Raspberry Pi OS Bookworm, Python 3.11**, USB camera or Pi CSI camera, a **DHT11** temperature/humidity sensor and an **I2S MEMS microphone**. All desk sensing other than the chair is on the Pi; there are no separate ESP32 sensor nodes, no PIR, no pressure sensor and no light sensor.
- Outputs: a **buzzer** with a transistor driver and a **pan servo** for the camera on hardware PWM. There is no lamp and no fan.
- **Mosquitto 2, FastAPI, SQLite, InfluxDB 2.7 and Grafana 11** hosted locally. SQLite retains sessions/settings during time-series outages. AWS Bedrock is an optional summary provider after the dashboard's aggregate-sharing setting is enabled.

This is a single-desk prototype. GPIO drivers are active-high. Software does not switch mains appliances. The buzzer and servo use their own suitably rated supply and driver; connect their grounds to the Pi's. Never power the servo directly from a GPIO pin.

## Wiring

| Device | Signal | Connection |
|---|---|---|
| Pi DHT11 | DATA | BCM4 physical pin 7 (pull-up resistor unless the module has one) |
| Pi DHT11 | VCC / GND | 3.3 V / GND |
| Pi I2S microphone | BCLK / LRCLK / DOUT | BCM18 physical pin 12 / BCM19 physical pin 35 / BCM20 physical pin 38 (the Pi's PCM pins) |
| Pi I2S microphone | VDD / GND | 3.3 V / GND |
| Buzzer driver | Control | Pi BCM24 physical pin 18 |
| Pan servo | Signal | Pi BCM13 physical pin 33 (hardware PWM channel 1) |
| Pan servo | V+ / GND | Separate 5 V servo supply / common GND with the Pi |

The servo uses kernel hardware PWM rather than software PWM, to avoid jitter. Enable it with `dtoverlay=pwm,pin=13,func=4` in `/boot/firmware/config.txt`. The I2S microphone also needs an I2S capture overlay matching the microphone module; check that it appears with `arecord -l`. The DHT11 sometimes fails a read on checksum or timing, so read it with retries. The Pi user needs `gpio`, `audio` and `video` group access.

The former `raspberry_pi/` gateway, which targeted the old BME280/BH1750 sensors and lamp/fan outputs, has been removed. A replacement with DHT11, I2S microphone, buzzer and servo support is pending; until it lands, nothing reads this hardware.

There is no distance (ToF) sensor and FocusGuard does not estimate viewing distance. Mount the camera steadily. Front view requires the head and both shoulders; hips may remain hidden behind the desk. Side view needs a reliable shoulder/hip pair. Select `CAMERA_VIEW=front` or `side`, recalibrate after moving the camera and report the view during evaluation. Relative image geometry is not measured depth or spinal curvature.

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

The API defaults to demo mode. Switch to Hardware in the dashboard once devices are online, or set `FOCUSGUARD_MODE=hardware` in `infrastructure/.env` before starting. Physical actuator commands are produced only in hardware mode. Backend data lives at `/app/data/focusguard.sqlite3` in a named Docker volume; InfluxDB/Grafana have separate named volumes. Ports are bound to loopback by default. The anonymous MQTT default is usable for local development; it is not reachable from other LAN devices until LAN access is configured below.

The model and Docker images require an initial download. After installation, core acquisition, rules, alerts, storage, dashboard and GPIO control run on the local network without an AI/cloud connection. Keep the API/rule service running on the Pi or local server for automatic actuation.

Use the native Raspberry Pi OS setup for Picamera2 and libcamera. Linux USB capture in a container requires explicit device passthrough such as `/dev/video0`, permissions and a validated container camera stack. For a Windows webcam, use the native PC camera setup. [PC camera guide](PC_CAMERA.md)

## Pi sensors

The DHT11 reports temperature in °C and relative humidity in %. It has no pressure reading.

The I2S microphone reports a numeric sound level in **dBFS**: decibels relative to the microphone's digital full scale, computed from the RMS of a short capture. It is uncalibrated: 0 dBFS is full scale, quieter sound is more negative, and the value is not dB SPL. Comparing it with a sound meter or the score's dB SPL bands needs a reference calibration, which has not been done. Audio samples stay on the Pi. MQTT carries only numeric levels.

## Smart Chair

Chair occupancy and movement come from the Smart Chair, not from FocusGuard firmware. Follow the Smart Chair repository's `README.md` and `docs/` to provision, flash and run the chair, its ESP32-S3 gateway and the Pi bridge (`python -m chair_mqtt.service`). Facts that matter to FocusGuard:

- Occupancy is a debounced digital seat contact reported as reliable events (`OCCUPIED`, `VACATED`, `STATE_SYNC`, `HEARTBEAT`), not a 1 Hz stream. A vacant chair deep-sleeps and can be silent for up to its heartbeat interval (900 s by default).
- Movement is raw MPU6050 accelerometer and gyroscope counts (±2 g, ±250 °/s), sampled at 25 Hz only while occupied and sent only while the chair is moving. There is no movement data for an empty chair.
- The chair has no wall clock; the Pi bridge records receipt times.
- FocusGuard uses `chair_mqtt.ChairClient` (installed by uv from the pinned release wheel) and never subscribes to the chair's `smartchair/v1/...` topics directly.

To connect the backend, set these in `backend/.env`. `CHAIR_NODE_ID`, `CHAIR_BRIDGE_ID` and `CHAIR_CONSUMER_ID` must match the Pi bridge's configuration; the bridge accepts receipts only from that consumer ID.

| Setting | Default / purpose |
| --- | --- |
| `CHAIR_ENABLED` | `false`; `true` starts the chair client with the API |
| `CHAIR_NODE_ID` / `CHAIR_BRIDGE_ID` | Required chair node and Pi bridge IDs |
| `CHAIR_CONSUMER_ID` | `focusguard-backend` |
| `CHAIR_MQTT_HOST` / `CHAIR_MQTT_PORT` | `127.0.0.1` / `8883`; an MQTT 5 broker |
| `CHAIR_MQTT_CLIENT_ID` | `focusguard-chair`; keep it stable so the broker session survives restarts |
| `CHAIR_MQTT_CA_FILE` | Broker CA certificate; omitted uses the system trust store |
| `CHAIR_MQTT_USERNAME` / `CHAIR_MQTT_PASSWORD` | Optional broker credentials, never returned to the browser |
| `CHAIR_MQTT_PLAINTEXT` | `false`; `true` disables TLS and is accepted only for a loopback broker |
| `CHAIR_DB` | `data/chair.sqlite3`; the library's durable receipt and fact store |
| `CHAIR_HEARTBEAT_S` / `CHAIR_MOVEMENT_BATCH_S` | `900` / `3`; match the chair configuration. Occupancy stays valid for `2 × heartbeat + 60 s`; movement expires about `batch + 2 s` after its last batch |

Chair facts reach the engine only in hardware mode. Occupancy becomes unavailable when its horizon passes, the bridge reports offline, or the client has lost the broker for 30 seconds; presence then falls back to the camera. `/api/state` reports `health.chair` (`disabled`, `misconfigured`, `connecting`, `connected`, `bridge_offline` or `error`) and a `chair` diagnostics object.

## Install the Raspberry Pi runtime

Use 64-bit Raspberry Pi OS Bookworm and its system Python 3.11 for the pinned camera stack. In Raspberry Pi Imager, choose the 64-bit Bookworm (Legacy) image. Install uv, then set the checkout path in each shell. The commands can run from any directory. [Raspberry Pi OS images](https://www.raspberrypi.com/software/operating-systems/) · [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

> **Pi gateway removed.** The former `raspberry_pi/` gateway (BME280/BH1750 sensors, lamp/fan/buzzer GPIO and an alternative camera owner) has been deleted. A new Pi-side process for the DHT11, I2S microphone, buzzer and pan servo is pending. Until it exists, hardware mode receives no environment telemetry and no actuator acknowledgements; the backend owns the camera, and the Smart Chair bridge (`python -m chair_mqtt.service`, from the Smart Chair repository) is the only other Pi service.

```bash
export FOCUSGUARD_DIR="$HOME/focusguard" # Replace with the absolute checkout path.
sudo apt update
sudo apt install python3-venv libgl1 libglib2.0-0 libportaudio2
cp -n "$FOCUSGUARD_DIR/backend/.env.example" "$FOCUSGUARD_DIR/backend/.env"
```

The API uses `backend/.venv` and reads `backend/.env`. Use the backend account if broker authentication is enabled. Set `FOCUSGUARD_MODE=hardware`, `MQTT_ENABLED=true` and `MQTT_HOST` to your broker's address.

For a CSI camera, install Picamera2 with apt and create the backend environment with system packages before its first sync. If the existing environment was created without system packages, recreate it with the same command. Set `CAMERA_BACKEND=picamera2` in `backend/.env`. [Raspberry Pi Picamera2 manual](https://pip-assets.raspberrypi.com/categories/659-raspberry-pi-high-quality-camera/documents/RP-008156-DS-7-picamera2-manual.pdf)

```bash
sudo apt install python3-picamera2
uv venv --python /usr/bin/python3 --system-site-packages "$FOCUSGUARD_DIR/backend/.venv"
```

Use `CAMERA_BACKEND=opencv` for USB cameras. Frames are processed in Python memory. The backend can stream a local MJPEG debug preview when explicitly enabled.

The project pins Pi OS Bookworm 64-bit/Python 3.11 to `mediapipe==0.10.18`, NumPy `1.26.4` and OpenCV `4.10.0.84`; that MediaPipe release provides a [CPython 3.11 ARM64 wheel](https://pypi.org/project/mediapipe/0.10.18/#files). Desktop dependencies use MediaPipe `0.10.32`. Both use the [Tasks PoseLandmarker API](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and the shared `backend/vision/posture.py` classifier. Revalidate package/wheel compatibility before changing OS or Python versions.

Pi 5 has a [VideoCore VII GPU](https://www.raspberrypi.com/products/raspberry-pi-5/). Its presence does not establish that a particular Python MediaPipe package supports acceleration on that GPU. CPU is the default. The backend accepts `VISION_DELEGATE=gpu` or `auto`, attempts initialization and logs CPU fallback when unavailable. Inspect the actual delegate and benchmark the target Pi; no Pi CPU/GPU throughput measurements are supplied.

The explicit model setup command verifies the versioned Lite `.task` model against SHA256 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a` and uses the configured `POSE_MODEL` path.

### Run the API with the Pi camera

This uses the same Python camera controls, calibration and diagnostics as the PC demo. Build or deploy `frontend/dist` using the frontend setup. Set `VISION_AUTOSTART=true`, `CAMERA_VIEW=front`, and `CAMERA_INDEX=0` in `backend/.env` for unattended capture. Set `CALIBRATION_FILE=data/calibration.json` to persist your upright baseline across restarts, then calibrate from the dashboard. Autostart applies in hardware mode. [Frontend setup](../frontend/README.md)

```bash
uv sync --project "$FOCUSGUARD_DIR/backend" --locked --python /usr/bin/python3 --no-dev --extra vision
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision python -m backend.vision.model --download
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The dashboard's debug preview is opt-in; normal status responses contain derived labels/geometry without image or landmark arrays. Stop capture to release the camera. See [Python camera controls](PC_CAMERA.md).

To open the dashboard on another computer while the Pi API stays on loopback, run `ssh -N -L 8000:127.0.0.1:8000 <user>@<pi-host>` on that computer, then open `http://127.0.0.1:8000` in its browser.

## MQTT topics

| Topic | Source | Metadata |
|---|---|---|
| `focusguard/gateway/environment` | Pi | temperature_c, humidity_percent (DHT11), noise_dbfs (I2S microphone), sensor_status |
| `focusguard/gateway/vision` | Pi | person_detected, posture, confidence, fps, inference_ms, vision_available, calibration/ambiguity flags |
| `focusguard/actuator` | Local rule service | buzzer, command_id, expires_at |
| `focusguard/gateway/actuator_state` | Pi | applied outputs, command_id, watchdog state |
| `focusguard/system/event` | Local rule service | warning/session event metadata |
| `focusguard/config` | Local rule service | persisted dashboard rule thresholds; retained for subscribers |
| `focusguard/gateway/status` | Pi | retained online/offline availability |

Commands are QoS 1 without retain; snapshots are current QoS 0 metadata; availability uses retained Last Will. Acknowledgements confirm GPIO software application, not that the buzzer actually sounded. Document that distinction in the physical demonstration.

## Authenticated LAN setup

Keep ports local for software-only use. If you're using the bundled Mosquitto service, set `FOCUSGUARD_DIR` as above and run `python3 "$FOCUSGUARD_DIR/infrastructure/setup.py"` once. Before connecting real boards over LAN:

1. Create `infrastructure/secrets/` and a Mosquitto password file with users `gateway` and `backend`. (The Smart Chair bridge uses its own MQTT 5 broker settings; see `docs/MQTT_BRIDGE_SERVICE.md` in the Smart Chair repository.) The supplied ACL restricts each publisher. Use Mosquitto's interactive password utility; passwords never appear in shell arguments:

   ```sh
   secrets_dir="$FOCUSGUARD_DIR/infrastructure/secrets"
   mkdir -p "$secrets_dir"
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd -c /secrets/mosquitto-passwords gateway
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd /secrets/mosquitto-passwords backend
   ```

2. Set `MQTT_USERNAME=backend`, its password and `MQTT_BIND_ADDRESS=0.0.0.0` in ignored `infrastructure/.env`. Keep the API on loopback unless LAN browser access is needed. If exposing it for a classroom demo, set `API_BIND_ADDRESS=0.0.0.0` on the trusted demo LAN; the prototype API has no multi-user authentication.
3. Start the authenticated override:

   ```sh
   docker compose --env-file "$FOCUSGUARD_DIR/infrastructure/.env" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.yaml" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.auth.yaml" up --build -d
   ```

4. For the native uv deployment, use the same Compose command with `up -d mosquitto` to start just the broker. Set its `backend` account in `backend/.env` and the `gateway` account in the replacement Pi gateway's configuration once it exists. Permit inbound TCP1883 from the intended LAN devices. For a broker outside a trusted local network, configure TLS on every client.

AWS Bedrock is optional: set `BEDROCK_MODEL_ID`, `AWS_REGION` and an AWS credential chain with permission to invoke that model. Docker can receive temporary AWS environment credentials from your local environment; do not commit them. Enable aggregate sharing in the dashboard and request a session summary. A local summary remains available if credentials, model access or internet fail. Raw imagery/audio is not part of the summary request.

## Verification and known boundaries

Use [the evaluation protocol](../evaluation/README.md) for posture labels, actual FPS and command-to-ack latency. Verify the full physical path by inducing a sustained pose violation, observing its event, seeing an actuator command and matching acknowledgement, and recording the buzzer response. Also test camera unplug/reconnect, stationary user, ambiguous second person, MQTT outage and unavailable AI.

The browser can demonstrate rules with simulated values or display native Python camera results. The frozen-landmark tuning regression matches 7/7 supplied screenshots. A separate native CPU pipeline probe matches 6/7, abstaining on extreme SLOUCH1 because newly extracted required evidence is cropped or unreliable. Live-camera accuracy, Pi throughput, physical actuation, and microphone and gyroscope accuracy require validation on the assembled desk. Thresholds and score weights remain prototype heuristics. [Tuning evidence](../evaluation/pc_dataset.md)

## Primary implementation references

- [Google MediaPipe Tasks Pose Landmarker Python guide](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and [official MediaPipe 0.10.18 release files](https://pypi.org/project/mediapipe/0.10.18/#files).
- [Adafruit CircuitPython DHT driver](https://docs.circuitpython.org/projects/dht/en/latest/) and [python-sounddevice](https://python-sounddevice.readthedocs.io/).
- [Paho MQTT client API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html), [GPIO Zero output devices](https://gpiozero.readthedocs.io/en/stable/api_output.html), [InfluxDB Docker Compose setup](https://docs.influxdata.com/influxdb/v2/install/use-docker-compose/).
