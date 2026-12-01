# Python camera and MediaPipe posture processing

MediaPipe landmark extraction, calibration, posture classification and temporal stabilization run in **Python on the backend machine**. Today that machine can be your PC; the same pipeline can run on a Raspberry Pi 5. The default **Python backend** input captures the camera attached to that machine. Optional **PC camera mode**, available in Demo workspace, captures the webcam of the computer opening the browser and transports its frames to Python.

The canonical classifier is `backend/vision/posture.py`. The Pi runs this same classifier inside the backend (there is no separate gateway). The frontend's `posture.ts` contains display types only. The browser's optional camera capture does not perform MediaPipe inference or classify posture; no browser SDK/WASM is needed.

**After the edge-case logic update, recalibrate upright once for each camera/person.** Previously saved v1 profiles remain readable, but profiles created before this update lack the new camera-relative levels and upper-body Z reference. These features become active after fresh calibration. Keep camera angle and chair height fixed.

## Install and start on the PC

Build the dashboard once with `npm ci` and `npm run build` from `frontend/`. Then run these commands from `backend/`:

```sh
uv run --locked --extra vision python -m backend.vision.model --download
uv run --locked --extra vision uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

uv installs the vision extra in `backend/.venv`. From another directory, add `--project /path/to/focusguard/backend` after `uv run`. The explicit model command needs network access when there is no verified local copy. The camera opens when requested in the dashboard or configured for hardware autostart.

## Start and calibrate

1. Open <http://127.0.0.1:8000/#/overview> and find **Python camera · pose lab**. Choose the **Backend camera index**, normally Camera 0, and **Front** or **Side**. Close other applications that hold that camera. The camera must be attached to the backend PC or Pi.
2. Click **Start backend camera**. Python opens the device and loads MediaPipe. No browser camera permission is needed. The panel reports the actual CPU/GPU delegate, FPS and inference time received from Python.
3. In Front view, frame one person with the **head and both shoulders visible**. Hips may stay behind the desk. A Side view benefits from a visible shoulder and hip. Keep the camera fixed with even lighting.
4. Sit upright at your usual desk distance, look ahead and click **Calibrate upright posture**. Hold still until **Calibrated** appears. Python requires at least 30 reliable frames over an observation interval; short tracking interruptions need not discard all progress. Recalibrate after changing the view, camera position or normal seating position.
5. Try sustained lateral tilt, moving your upper body forward, lowering your head and reclining. **Python tracking diagnostics** shows the candidate, reason code, upper/full-body tracking, processed frame count and reliability. The backend terminal provides the same state transitions and performance details.
6. Optionally enable **Enable local debug preview** to see an MJPEG image with a skeleton drawn by Python. The preview is **off by default**. Without it, the dashboard receives labels and derived diagnostics without camera images or body landmark arrays. Mirror preview changes display orientation only.
7. Click **Stop camera** to release it. A capture started from this panel also stops when the page is hidden or left. A pre-existing headless Python pipeline is only observed and is not stopped merely by leaving this dashboard. Stopping does not silently replace observed vision with generated posture; in demo mode, use **Use simulated vision** explicitly.

In **Demo workspace**, the camera replaces vision only. Environment, chair occupancy/movement and the buzzer remain simulated. Simulated presence follows fresh reliable camera presence; this is not an independent physical sensor measurement. In **Real hardware**, Python camera metadata is the `hardware_camera` vision source and joins the actual Pi sensors and the Smart Chair; missing sensor values remain unavailable. Switching mode stops the previous camera owner and clears its evidence.

## PC camera mode for tests and demos

1. In **Demo workspace**, enable **PC camera mode** in the camera panel. Python first releases its native camera, then the browser asks for webcam permission. Use the loopback URL above or an HTTPS deployment for browser camera access. No microphone is requested.
2. Allow camera permission, select Front/Side and calibrate upright. The video preview is local to the browser; the resulting pose labels, diagnostics and calibration progress come from Python. The browser sends JPEG frames at up to 640×480 and 10 FPS, with only one frame awaiting a Python response.
3. Disable **PC camera mode** or stop PC capture to release browser tracks and restore the previous backend camera profile. Camera index, view, debug preview and numeric calibration are preserved independently. A previously running/loading backend camera resumes; a previously idle backend selection stays idle. Browser calibration never overwrites the backend's persisted calibration file.
4. Permission denial, unplugging the browser webcam, hiding/leaving the panel, or losing its WebSocket also closes PC capture and restores the prior backend input. A connection that never attaches expires after 45 seconds; an attached idle connection expires after 10 seconds. Native model startup may take longer for the first result. If reopening the native camera fails, the panel reports its error and the terminal explains it; restart that camera explicitly.

Only one browser PC-camera lease can own the pipeline. A second tab cannot replace it or disable it with another token. A restored native pipeline is backend-managed and continues after navigation; subsequent browser cleanup does not stop it. Switching workspace, explicitly selecting simulation, or the global API Stop cancels the lease without restarting native capture behind the new selection. PC camera mode is disabled in Real hardware workspace; direct Python/Pi capture remains available there.

Camera input changes split sessions and clear posture timers so observations from different cameras are not combined. `inputMode` identifies the current transport; stored live-camera metadata includes `vision_input: python_backend|pc_camera` in addition to the existing `vision_source`. Turning PC mode off selects backend camera input, rather than generated posture.

## Labels and limits


For unattended restarts, set `CALIBRATION_FILE=backend/data/vision-calibration.json`
before starting the API, calibrate once through the dashboard and leave the camera
fixed. Python atomically saves numeric baseline geometry after calibration is
ready. With `VISION_AUTOSTART=true` in hardware mode, the service can restore that
validated baseline for the selected view. Missing, legacy or wrong-view files
log a warning and require calibration; the service never learns an arbitrary
startup posture automatically. Without `CALIBRATION_FILE`, calibration remains
in memory and no baseline file is written. Recalibrate after changing the person,
camera, zoom or seating position.

Pose Lite extracts head and upper-body landmarks. The trained GeoLifter and
residual adapter produce the posture candidate, and FocusGuard stabilizes it
against the selected camera's upright calibration. The front camera can track the
upper body when the desk hides the hips.

With background people, Python selects a desk subject only when its reliable head/shoulders clearly dominate (at least 1.5× the next valid shoulder span), or all other detections are small/cropped fragments. Similar-size competitors or a large in-frame person with unreliable core points stay `UNKNOWN`. This blocks handoff to a smaller background pose while the unreliable foreground body is still detected. Status keeps the raw detected-person count and a derived `subject` selection diagnostic. This is geometric foreground selection, not identity tracking: it cannot guarantee the same person if detections disappear or people exchange positions. Recalibrate for a different user.

| Label | Meaning |
|---|---|
| `GOOD` | Reliable geometry remains near the calibrated upright baseline. |
| `SLOUCH` | Relative head/neck collapse or whole upper-body lowering/reclining, including an upright-looking face. |
| `LEAN_FORWARD` | Relative approach/torso evidence, or corroborating large world neck change with raised shoulders at another apparent size. |
| `LEAN_LEFT_RIGHT` | Lateral head/shoulder or torso tilt; left and right are grouped. |
| `NO_PERSON` | No person detected in a frame; distinct from unavailable camera input. |
| `UNKNOWN` | Confidence under the model's 0.55 floor, insufficient body/head-bow evidence, ambiguous competing people, or unusable geometry. Cropped hips alone do not block Front upper-body tracking. |

The service requires 600 ms of stable posture evidence. The classifier reports
UNKNOWN when the pose is unreliable or the model is not confident enough. The desk model classifies before calibration (zero-cal); calibration is an upright baseline that sharpens the result, and the Console recommends it with a card. Earlier
geometric-classifier landmark fixtures remain available for historical comparison.

## Terminal debugging

The `focusguard.vision` logger reports startup, requested/actual delegate, camera backend/index, calibration, posture/candidate/reason changes, FPS, inference milliseconds, selected subject/raw person count, Z source/neck angle, errors and resource release. INFO output includes periodic reports about every two seconds and rate-limited transitions; DEBUG adds numerical geometry, including the new level/depth ratios, without frames or landmark arrays.

Set `FOCUSGUARD_LOG_LEVEL=DEBUG` in `backend/.env` and restart the backend. Return to `INFO` for normal use. Check the terminal when the panel reports a camera, missing dependency, model, or GPU initialization failure. An unavailable GPU falls back to CPU and reports that actual delegate.

## Adapted posture and phone model

The backend uses the adapted desk model for native and browser cameras. Pose Lite
provides landmarks to the neural posture classifier, and YOLOX-Nano provides a
local phone indicator. An existing POSTURE_MODEL=mediapipe setting selects the
adapted model on upgrade. Calibrate upright again for the selected camera profile.

A phone held in hand also feeds ParentSense activity checks, but only as a hint: after
about 3 s of agreement it opens a cloud check, and only the cloud verdict reaches the
ledger, an evidence photo or the buzzer. The thresholds are settings
(`DESK_PHONE_*`, see `backend/API.md`) and their defaults are unmeasured; no false-positive
rate exists yet. Without a cloud bridge the check ends as unverified, and scheduled checks stay off.

The default window is 6 samples taken at least 0.5 s apart, and the samples are dropped when two are
more than 1.5 s apart (or a person is lost or the camera moves). A Pi that completes pose plus phone
detection slower than about 0.7 samples per second therefore never fills the window and never
fires the hint. That fails safe (checks fall back to the usual schedule) but is silent, so read a
missing hint as "unknown", not "no phone". Posture accuracy and Pi frame rate are also unmeasured.

Pan tracking uses the selected subject's shoulder midpoint. A settled camera
with a valid upright calibration uses the full posture features, including
frame-relative height and body scale. A servo pulse (one the servo actually
accepted) invalidates the previous view's baseline. Classification and calibration pause during movement and
settling. Once settled, the model uses camera-independent features until a new
upright calibration finishes. A saved calibration from an older pan-enabled
version, or a fixed-camera one while pan tracking is on, needs to be collected again.

## Raspberry Pi 5 deployment

Raspberry Pi 5 has a VideoCore VII GPU, but MediaPipe delegate availability depends on its package build and graphics stack. CPU is the standard default. Set `VISION_DELEGATE=gpu` or `auto` to attempt GPU initialization with a logged CPU fallback; inspect the reported actual delegate and measure on the target Pi. See [Pi 5 specifications](https://www.raspberrypi.com/products/raspberry-pi-5/) and [MediaPipe's Python Pose Landmarker guide](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python).

Use the project-supported 64-bit Raspberry Pi OS Trixie / system Python 3.13 environment with `--extra vision --extra hardware` and its platform dependency pins. USB cameras use `HARDWARE_PROFILE=laptop`; CSI cameras use `HARDWARE_PROFILE=pi` with the OS-provided Picamera2/libcamera stack. The general Python setup supports Raspberry Pi OS 64-bit; package/wheel compatibility still needs the target environment. See [MediaPipe Python setup](https://developers.google.com/edge/mediapipe/solutions/setup_python) and [HARDWARE.md](HARDWARE.md) for installation and GPIO deployment.

For headless direct-backend capture, configure `FOCUSGUARD_MODE=hardware`, `VISION_AUTOSTART=true`, `CAMERA_INDEX=0` and `CAMERA_VIEW=front` before starting the API. Autostart is ignored in demo mode. This avoids requiring an open dashboard to keep camera processing running. The backend is the only camera owner. On the Pi with `PAN_TRACKING` on, the pan servo turns the camera toward the person; posture stays `UNKNOWN` while it moves, and the display-only `lux_estimate` is an estimate from the image, unavailable while moving or on an OpenCV camera.

## Model and privacy

`python -m backend.vision.model --download` validates/reuses a project model or explicitly downloads the [official version-1 lite pose bundle](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task). The SHA256 is `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a`. Existing verified Pi/model files can be reused. `POSE_MODEL` selects another local path, which must match the pinned artifact. A mismatch fails rather than silently substituting a model.

Raw frames and landmarks exist in memory for inference; the normal status JSON contains `landmarks: []` and derived geometry/labels only. **PC camera mode sends browser JPEG frames to the configured local Python backend**, including over the local network when the browser and backend are on different machines. Its dedicated same-origin, token-bound WebSocket accepts complete JPEGs only, capped at 512 KiB and 1280×960 before native decoding. Frames are not saved, logged or forwarded to cloud AI. Keep the backend on your local machine/trusted local deployment. The explicitly enabled backend MJPEG preview transmits images in the opposite direction without saving them. Stop or disable preview to end that stream. SQLite, Influx, CSV and optional Gemini summaries contain derived/aggregate metadata, never image recordings, audio or landmark arrays. No microphone is opened. This project does not add analytics; Google's [MediaPipe Tasks privacy notice](https://developers.google.com/edge/mediapipe/solutions/tasks#mediapipe_tasks_privacy_notice) describes SDK metrics and on-device inputs. Review SDK behavior when upgrading.

MediaPipe and the BlazePose GHUM model are Apache-2.0; see the [official model card](https://storage.googleapis.com/mediapipe-assets/Model%20Card%20BlazePose%20GHUM%203D.pdf) for the model family and limitations.

## Troubleshooting

| Symptom | Action |
|---|---|
| Camera cannot open / device busy | Check backend camera index, connect the camera to the backend machine, close other camera applications, and check OS camera privacy permissions for Python/desktop apps. |
| Browser is on another PC | Default controls operate the backend machine's camera. Enable PC camera mode in Demo workspace to use the browser computer's webcam; camera access requires a secure browser context. |
| PC camera permission denied / connection lost | Allow browser camera permission and check the API connection. The previous backend profile is restored automatically; verify its status/terminal before retrying. |
| Missing `mediapipe`, `cv2` or model | Run the model setup and server commands above with `--extra vision`. |
| GPU initialization fails | Read the fallback reason in the terminal. Use CPU for compatibility and benchmark the target Pi separately. |
| UNKNOWN / calibration never completes | Keep the head and both shoulders visible in Front view, improve lighting and hold still while calibrating. Check reason/candidate and reliable-frame progress. |
| Panel detects a label but desk posture is UNKNOWN | Check engine confidence threshold, source/mode, staleness and API connection. Reliability must meet configured settings. |
| Preview is blank | Start the Python camera, enable the local debug preview, and check the terminal. Preview is unavailable by default and does not control inference. |
| Camera stopped after changing tabs | A camera started by this panel intentionally stops when hidden. Return and start it again, or use hardware-only headless autostart for continuous deployment. |
