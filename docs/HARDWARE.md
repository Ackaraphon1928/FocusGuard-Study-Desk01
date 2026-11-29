# FocusGuard hardware and local deployment

The dashboard defaults to simulated readings. Camera capture, MediaPipe inference, calibration and posture rules run in Python on the backend PC or Pi; React sends controls and displays derived results. On the Pi the backend is the single edge program: in hardware mode it reads the DHT11, the I2S microphone and the camera in-process, drives the buzzer and the pan servo, and receives the chair through `chair_mqtt`. No separate gateway process and no gateway MQTT topics exist. Wiring, sensing performance and camera FPS still require measurement on the team's hardware; record them in [`../pi_hub/docs/BENCH_RESULTS.md`](../../pi_hub/docs/BENCH_RESULTS.md) (empty until measured, so this guide quotes no figures).

## Selected stack and hardware

- **Smart Chair** (separate project, [github.com/Okumans/chair](https://github.com/Okumans/chair); the backend installs its v1.2 `chair-mqtt` wheel): ESP32-C3 SuperMini with a two-wire digital seat-occupancy contact and an MPU6050, encrypted ESP-NOW to an ESP32-S3 gateway, UART to a Pi bridge, MQTT 5. Its wiring, firmware, protocol and bridge deployment are documented in that repository, not here. FocusGuard consumes it only through the `chair_mqtt` library (`backend/chair.py`). The former Node A (FSR divider, VL53L0X ToF, optional MPU-6050 over Wi-Fi MQTT) has been removed.
- **Raspberry Pi 4/5, 64-bit Raspberry Pi OS Trixie, system Python 3.13**, a Pi CSI camera (a USB camera works with `HARDWARE_PROFILE=laptop`), a **DHT11** temperature/humidity sensor and an **I2S MEMS microphone**. All desk sensing other than the chair is on the Pi; there are no separate ESP32 sensor nodes, no PIR, no pressure sensor and no light sensor.
- Outputs: a passive **buzzer** (2500 Hz tone) with a transistor driver, and a continuous-rotation **pan servo** that turns the camera on hardware PWM. There is no lamp and no fan.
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

The servo uses kernel hardware PWM rather than software PWM, to avoid jitter. Enable it with `dtoverlay=pwm,pin=13,func=4` in `/boot/firmware/config.txt`. The I2S microphone also needs an I2S capture overlay matching the microphone module; check that it appears with `arecord -l`. The DHT11 sometimes fails a read on checksum or timing, so read it with retries. The Pi user needs `gpio`, `audio` and `video` group access (`sudo usermod -aG video,gpio,audio $USER`, then log in again).

The backend reads and drives all of this itself (`backend/hardware/`, wired up by `backend/hardware_runtime.py`). The former `raspberry_pi/` gateway, which targeted the old BME280/BH1750 sensors and lamp/fan outputs, has been removed.

There is no distance (ToF) sensor and FocusGuard does not estimate viewing distance. Mount the camera steadily. Front view requires the head and both shoulders; hips may remain hidden behind the desk. Side view needs a reliable shoulder/hip pair. Select `CAMERA_VIEW=front` or `side`, recalibrate after moving the camera and report the view during evaluation. Relative image geometry is not measured depth or spinal curvature.

## Start the complete local server

Install Docker with Compose, then from the repository root:

```sh
python infrastructure/setup.py
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml config --quiet
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up --build -d
```

Open the application at **http://localhost:8000**, Grafana at **http://localhost:3001**, and InfluxDB at **http://localhost:8086**. Grafana and InfluxDB usernames are `focusguard`; generated passwords and the Influx token are in the ignored `infrastructure/.env`. No fixed passwords are committed. The dashboard provisioned under Grafana's FocusGuard folder reads the `desk_conditions` measurement. Choose **demo** for simulated data or **hardware** for real observations; they use separate tags.

The first run initializes persistent volumes. The setup script keeps existing credentials unchanged. Changing an initialization password in `.env` does not rotate an existing InfluxDB/Grafana volume's password. Use those applications' account settings for rotation. Stop without deleting history using:

```sh
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml down
```

The API defaults to demo mode. Switch to Hardware in the dashboard once devices are online, or set `FOCUSGUARD_MODE=hardware` in `infrastructure/.env` before starting. The sensor readers run, the buzzer sounds and system events are published to MQTT only in hardware mode. The Docker image is not set up for Pi GPIO, camera or microphone access, so run the Pi hardware natively. Backend data lives at `/app/data/focusguard.sqlite3` in a named Docker volume; InfluxDB/Grafana have separate named volumes. Ports are bound to loopback by default. The anonymous MQTT default is usable for local development; it is not reachable from other LAN devices until LAN access is configured below.

The model and Docker images require an initial download. After installation, core acquisition, rules, alerts, storage, dashboard and GPIO control run on the local network without an AI/cloud connection. Keep the API running on the Pi for buzzer alerts and pan tracking.

Use the native Raspberry Pi OS setup for Picamera2 and libcamera. Linux USB capture in a container requires explicit device passthrough such as `/dev/video0`, permissions and a validated container camera stack. For a Windows webcam, use the native PC camera setup. [PC camera guide](PC_CAMERA.md)

## Pi sensors

The DHT11 (`temperature_c`, `humidity_percent`; source `pi_environment`) reports temperature in °C and relative humidity in %. It has no pressure reading. A failed read (the DHT11 often fails on checksum or timing) is retried; a reading that is not fresh is unavailable, never 0.

The I2S microphone reports a numeric sound level in **dBFS**: decibels relative to the microphone's digital full scale, computed from the RMS of each 1 s block of one continuously open input stream (the first 0.5 s after the stream opens is discarded, because the INMP441 output is a power-up transient then), after a linear detrend and a 100 Hz high-pass that removes the MEMS mic's low-frequency drift. It is uncalibrated: 0 dBFS is full scale, quieter sound is more negative, and the value is not dB SPL. Comparing it with a sound meter or the score's dB SPL bands needs a reference calibration, which has not been done. Audio samples stay on the Pi in memory and are reduced to one number (source `pi_audio`, `noise_dbfs`); nothing is recorded or published except that level. Settings `noise_warning_dbfs` (default -20, provisional) and `quiet_dbfs` (default -50, must be below the warning level) set the noise rule and the score's quiet end.

The dashboard also shows a light level (`lux_estimate`) that is **estimated from the camera image**. It is display-only, not a sensor reading, does not feed the score or any rule, and is unavailable while the camera is moving or when the camera is an OpenCV one.

## Pan tracking, buzzer and `state.hardware`

The continuous-rotation pan servo turns the camera toward the person. For a large offset, the tracker can renew an 85 ms speed command across frames, ramping up from half of `SERVO_SPEED` and slowing down before it brakes. Renewal requires pose results less than 75 ms apart, with each frame less than 75 ms old. The PWM driver brakes when the last command expires. If the subject gets no closer to centre for about 300 ms, the tracker settles and tries a pulse at the configured speed.

Near the centre or with slower inference, the tracker uses 45–85 ms pulses. After braking or after a pulse, it waits for a frame captured at least 120 ms later before making another correction. If the first settled frame puts the person on the opposite side of centre, the tracker waits for another reading past the start threshold before reversing. While the camera is moving or settling, posture is `UNKNOWN` and `lux_estimate` is unavailable. Tracking uses the camera's own frames locally. `PAN_TRACKING=0|1` overrides the default, which is on only for the `pi` profile with a working servo and never with a stand-in servo.

On the Pi, check that the camera follows slow and fast seated movement in both directions and settles near centre without swinging back and forth. Check tracking FPS and inference time under normal load if large moves still look stepped. Confirm the servo moves reliably at the lower command speeds in both directions.

### Calibrated continuous pan

The tracker can carry a large correction through to centre in one move when both `SERVO_PAN_LEFT` and `SERVO_PAN_RIGHT` are configured. The driver adjusts speed every 20 ms and recalculates the remaining travel from new poses. The 85 ms expiry still applies. The existing controller handles uncalibrated setups and slower pose streams.

1. Use the final mount, camera mode, `SERVO_SPEED`, `SERVO_INVERT` and neutral trim. Set `FOCUSGUARD_LOG_LEVEL=DEBUG` and look for `Pan pose` lines while tracking. The reported frame age and the gap between usable poses should generally stay below 75 ms under normal load.
2. With the backend stopped so only the bench tool owns PWM, mark a stationary target near the centre of the camera view. Use bounded servo jogs and record the target's horizontal position as a fraction of frame width. Test each direction from a similar starting camera position. Find the lowest command that moves the mounted camera reliably. Measure the target's motion during the driven portion at that command and again at `SERVO_SPEED`. Convert each to an error rate as `2 * abs(x_end - x_start) / seconds`. Measure coast as `2 * abs(x_settled - x_at_brake)`, using the largest repeatable coast from the tested speeds.
3. Set each value to `min_speed,min_rate,max_rate,coast`. Left and right refer to the subject's side of the **image**, including the effect of `SERVO_INVERT`. Restart the backend and look for `action=move` in the `Pan pose` lines. Compare five large seated shifts in each direction with and without the calibration. Check how many complete as one move and how far the camera passes centre. Unset both calibration values to return to the hybrid tracker.

The buzzer plays two 0.12 s beeps for warning events flagged to beep, in hardware mode only. It is a passive buzzer driven at 2500 Hz.

`/api/state` reports `hardware` (`profile`, `parts` for `servo`, `buzzer`, `dht11` and `mic` each with `status` of `ok`, `stand_in`, `unavailable` or `disabled` plus an `error`, and `tracking.enabled`) and `vision_runtime.trackerState` and `cameraMoving`. A missing part never stops the others: `stand_in` means a logging stand-in is used instead of the real device (for example on a laptop), `unavailable` means it failed to start.

## Smart Chair

Chair occupancy and movement come from the Smart Chair, not from FocusGuard firmware. Follow the Smart Chair repository's `README.md` and `docs/` to provision, flash and run the chair, its ESP32-S3 gateway and the Pi bridge (`python -m chair_mqtt.service`). Facts that matter to FocusGuard:

- Occupancy is a debounced digital seat contact reported as reliable events (`OCCUPIED`, `VACATED`, `STATE_SYNC`, `HEARTBEAT`), not a 1 Hz stream. A vacant chair deep-sleeps and can be silent for up to its heartbeat interval (900 s by default).
- Movement is raw MPU6050 accelerometer and gyroscope counts (±2 g at 16384 counts/`g`, ±250 °/s at 131 counts/°/s), sampled at 25 Hz only while occupied and sent only while the chair is moving. FocusGuard scales gyro RMS (`gyro_x/y/z`), removes per-batch DC gravity for dynamic accelerometer RMS (`accel_x/y/z`, `accel_dyn_g`), and tracks motion episodes (`duration_ms`, `FINAL_END_REASONS`, `health_flags` bit 0 `IMU_UNAVAILABLE`, and `MOVEMENT_LOSS`). There is no movement data for an empty chair. `ChairClient.set_config()` is kept out of MVP.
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

Chair facts reach the engine only in hardware mode. Occupancy becomes unavailable when its horizon passes, the bridge reports offline, or the client has lost the broker for 30 seconds; presence then falls back to a confident, unambiguous single camera person (and Study Condition Score continues using camera fallback). `/api/state` reports `health.chair` (`disabled`, `misconfigured`, `starting`, `connecting`, `connected`, `bridge_offline`, `unreachable` or `error`) and a `chair` diagnostics object with `error`, `hint`, `connecting_since`, `imu_available`, and `episode_open`.

**Chair not connecting.** In hardware mode the Devices page's Smart Chair card shows the connection status, any error and any configuration hint whenever the chair is not connected. After 30 seconds of connecting it reads "Unreachable". `chair-mqtt` 1.2.0 does not report why a TLS connect failed, so check the hint: port 1883 is plain MQTT and needs `CHAIR_MQTT_PLAINTEXT=true` (loopback broker only), while port 8883 is TLS and needs `CHAIR_MQTT_PLAINTEXT=false`. Then check that the broker and the Pi bridge are running. This behaviour is covered by software tests only; it has not been exercised against the Pi's broker.

## Install the Raspberry Pi runtime

Use 64-bit **Raspberry Pi OS Trixie** and its system Python 3.13; the apt-installed Picamera2 only works with the system Python. Install uv, then set the checkout path in each shell. The commands can run from any directory. [Raspberry Pi OS images](https://www.raspberrypi.com/software/operating-systems/) · [Install uv](https://docs.astral.sh/uv/getting-started/installation/)

> **One Pi program.** The backend owns the camera, DHT11, microphone, buzzer and pan servo. There is no separate Pi gateway. The Smart Chair bridge (`python -m chair_mqtt.service`, from the Smart Chair repository) is the only other Pi service.

1. Install the system packages (Picamera2 and lgpio are not pip packages):

   ```bash
   sudo apt update
   sudo apt install -y python3-picamera2 python3-lgpio libportaudio2 libgl1 libglib2.0-0
   ```

2. Enable the servo's hardware PWM by adding this line to `/boot/firmware/config.txt`, then reboot. Keep the I2S microphone overlay that is already set up:

   ```text
   dtoverlay=pwm,pin=13,func=4
   ```

3. Put the user in the device groups and log in again: `sudo usermod -aG video,gpio,audio $USER`.
4. Create the environment with system packages (so it sees Picamera2) and sync with both extras. If the existing environment was created without system packages, recreate it:

   ```bash
   export FOCUSGUARD_DIR="$HOME/focusguard" # Replace with the absolute checkout path.
   cp -n "$FOCUSGUARD_DIR/backend/.env.example" "$FOCUSGUARD_DIR/backend/.env"
   cd "$FOCUSGUARD_DIR/backend"
   uv venv --system-site-packages --python /usr/bin/python3
   uv sync --locked --python /usr/bin/python3 --no-dev --extra vision --extra hardware
   ```

The API uses `backend/.venv` and reads `backend/.env`. `backend/.env.example` is the Pi desk configuration: `FOCUSGUARD_MODE=hardware`, `VISION_AUTOSTART=true`, `SERVO_INVERT=1` for the current mount, and the Smart Chair on the loopback Mosquitto (`CHAIR_NODE_ID=chair-01`, `CHAIR_BRIDGE_ID=pi-01`, `CHAIR_CONSUMER_ID=backend-01`, port 1883, `CHAIR_MQTT_PLAINTEXT=true`); the chair IDs must match the bridge's `bridge.toml`. `backend/.env.demo.example` keeps the simulator defaults for a laptop. `MQTT_ENABLED=true` with `MQTT_HOST` is only needed to publish system events (use the backend account if broker authentication is enabled).

### Hardware settings

Set these in `backend/.env` (all optional; `backend/.env.example` lists them):

| Setting | Default / purpose |
| --- | --- |
| `HARDWARE_PROFILE` | `pi`, `laptop` or `none`. Auto-detected from `/proc/device-tree/model` when unset. `pi` uses Picamera2, the DHT11, the microphone, the buzzer and the servo; `laptop` uses the OpenCV camera with logging stand-ins for the servo and buzzer and no DHT11; `none` disables the hardware layer entirely (tests use it) |
| `PAN_TRACKING` | `0` or `1`. Default on only for `pi` with a working servo; never on with a stand-in servo. Any other value stops startup |
| `CAMERA_INDEX` / `CAMERA_WIDTH` / `CAMERA_HEIGHT` | `0` / `640` / `480` |
| `CAMERA_ROTATE` | `0` or `180`; use `180` if the picture is upside down (then recheck the servo direction) |
| `CAMERA_FULL_FOV` | `1` uses the full sensor view (Pi only; the height then follows the sensor aspect ratio); `0` keeps the default cropped mode |
| `CAMERA_SENSOR_MODE` | `WxH`, for example `2304x1296`; forces a sensor mode (Pi only, needs `CAMERA_FULL_FOV=1`) |
| `SERVO_INVERT` | Flip the servo direction if it turns away from you |
| `SERVO_NEUTRAL_TRIM` | Fix the servo stop point (default `0.0`) |
| `SERVO_SPEED` | Pulse speed (default `0.08`) |
| `MIC_DEVICE` | Microphone name or index; the default matches common I2S names. A value that matches no input is an error. List devices with `python -m sounddevice` |

Hardware readers (DHT11, microphone) run only while the workspace is in hardware mode. Frames are processed in Python memory. The backend can stream a local MJPEG debug preview when explicitly enabled. `CAMERA_BACKEND` no longer exists; the profile selects the camera.

The vision extra pins the Pi's ARM64 packages (`mediapipe==1.2.3`, NumPy 2.2+, `opencv-contrib-python` 4.12+); desktop installs use MediaPipe `0.10.32`. Both use the [Tasks PoseLandmarker API](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and the shared `backend/vision/posture.py` classifier. Revalidate package compatibility before changing the OS or Python version.

Pi 5 has a [VideoCore VII GPU](https://www.raspberrypi.com/products/raspberry-pi-5/). Its presence does not establish that a particular Python MediaPipe package supports acceleration on that GPU. CPU is the default. The backend accepts `VISION_DELEGATE=gpu` or `auto`, attempts initialization and logs CPU fallback when unavailable. Inspect the actual delegate and benchmark the target Pi; no Pi CPU/GPU throughput measurements are supplied.

The explicit model setup command verifies the versioned Lite `.task` model against SHA256 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a` and uses the configured `POSE_MODEL` path.

### Run the API with the Pi camera

This uses the same Python camera controls, calibration and diagnostics as the PC demo. Build or deploy `frontend/dist` using the frontend setup. Set `VISION_AUTOSTART=true`, `CAMERA_VIEW=front`, and `CAMERA_INDEX=0` in `backend/.env` for unattended capture. Set `CALIBRATION_FILE=data/calibration.json` to persist your upright baseline across restarts, then calibrate from the dashboard. Autostart applies in hardware mode. [Frontend setup](../frontend/README.md)

```bash
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision --extra hardware python -m backend.vision.model --download
uv run --project "$FOCUSGUARD_DIR/backend" --locked --no-dev --extra vision --extra hardware uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The dashboard's debug preview is opt-in; normal status responses contain derived labels/geometry without image or landmark arrays. Stop capture to release the camera. See [Python camera controls](PC_CAMERA.md).

To open the dashboard on another computer while the Pi API stays on loopback, run `ssh -N -L 8000:127.0.0.1:8000 <user>@<pi-host>` on that computer, then open `http://127.0.0.1:8000` in its browser.

## MQTT topics

MQTT is outbound only for FocusGuard's own data. The desk sensors, camera, buzzer and servo are in-process and use no MQTT topics. The old `focusguard/gateway/*`, `focusguard/actuator`, `focusguard/config` and `actuator_state` topics and `POST /api/telemetry` no longer exist; they described the removed Pi gateway.

| Topic | Source | Metadata |
|---|---|---|
| `focusguard/system/event` | Backend | warning and session event metadata (QoS 1, not retained); hardware-mode events only |

The Smart Chair uses its own `smartchair/v1/...` MQTT 5 topics through `chair_mqtt.ChairClient`; FocusGuard never subscribes to them directly. The buzzer is driven directly by the backend, so no acknowledgement exists: the software knows it played the beeps, not that they were audible. Say so in the physical demonstration.

## Authenticated LAN setup

Keep ports local for software-only use. If you're using the bundled Mosquitto service, set `FOCUSGUARD_DIR` as above and run `python3 "$FOCUSGUARD_DIR/infrastructure/setup.py"` once. Before exposing the broker over LAN:

1. Create `infrastructure/secrets/` and a Mosquitto password file with the single user `backend`. (The Smart Chair bridge uses its own MQTT 5 broker settings; see `docs/MQTT_BRIDGE_SERVICE.md` in the Smart Chair repository.) The supplied ACL restricts each publisher. Use Mosquitto's interactive password utility; passwords never appear in shell arguments:

   ```sh
   secrets_dir="$FOCUSGUARD_DIR/infrastructure/secrets"
   mkdir -p "$secrets_dir"
   docker run --rm -it -v "$secrets_dir:/secrets" eclipse-mosquitto:2.0.20 mosquitto_passwd -c /secrets/mosquitto-passwords backend
   ```

2. Set `MQTT_USERNAME=backend`, its password and `MQTT_BIND_ADDRESS=0.0.0.0` in ignored `infrastructure/.env`. Keep the API on loopback unless LAN browser access is needed. If exposing it for a classroom demo, set `API_BIND_ADDRESS=0.0.0.0` on the trusted demo LAN; the prototype API has no multi-user authentication.
3. Start the authenticated override:

   ```sh
   docker compose --env-file "$FOCUSGUARD_DIR/infrastructure/.env" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.yaml" \
     -f "$FOCUSGUARD_DIR/infrastructure/compose.auth.yaml" up --build -d
   ```

4. For the native uv deployment, use the same Compose command with `up -d mosquitto` to start just the broker. Set its `backend` account in `backend/.env`. Permit inbound TCP1883 from the intended LAN devices. For a broker outside a trusted local network, configure TLS on every client.

AWS Bedrock is optional: set `BEDROCK_MODEL_ID`, `AWS_REGION` and an AWS credential chain with permission to invoke that model. Docker can receive temporary AWS environment credentials from your local environment; do not commit them. Enable aggregate sharing in the dashboard and request a session summary. A local summary remains available if credentials, model access or internet fail. Raw imagery/audio is not part of the summary request.

## Verification and known boundaries

Use [the evaluation protocol](../evaluation/README.md) for posture labels and actual FPS. Verify the physical path by inducing a sustained pose violation, observing its event and recording whether the buzzer sounded. Also test pan tracking (the camera follows a moving person and posture stays `UNKNOWN` until it settles), camera unplug/reconnect, stationary user, ambiguous second person, MQTT outage and unavailable AI. Put measured results in `../../pi_hub/docs/BENCH_RESULTS.md`.

The browser can demonstrate rules with simulated values or display native Python camera results. The frozen-landmark tuning regression matches 7/7 supplied screenshots. A separate native CPU pipeline probe matches 6/7, abstaining on extreme SLOUCH1 because newly extracted required evidence is cropped or unreliable. Live-camera accuracy, Pi throughput, pan-tracking behavior, physical actuation, and microphone and gyroscope accuracy require validation on the assembled desk. Thresholds and score weights remain prototype heuristics. [Tuning evidence](../evaluation/pc_dataset.md)

## Primary implementation references

- [Google MediaPipe Tasks Pose Landmarker Python guide](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python) and [official MediaPipe 0.10.18 release files](https://pypi.org/project/mediapipe/0.10.18/#files).
- [Adafruit CircuitPython DHT driver](https://docs.circuitpython.org/projects/dht/en/latest/) and [python-sounddevice](https://python-sounddevice.readthedocs.io/).
- [Paho MQTT client API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html), [GPIO Zero output devices](https://gpiozero.readthedocs.io/en/stable/api_output.html), [InfluxDB Docker Compose setup](https://docs.influxdata.com/influxdb/v2/install/use-docker-compose/).
