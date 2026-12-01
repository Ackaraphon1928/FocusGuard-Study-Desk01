# Verification record

Most recently checked on 28 October 2026 in the supplied Windows workspace. Earlier dated sections retain historical results. The frontend is React / TypeScript / Tailwind, built with Node.js 24 LTS and Vite.

## Current relative-posture and edge-case correction (28 October)

All posture logic remains in the shared Python classifier. Added camera-centred head/shoulder levels normalized by shoulder width; upper-body world/normalized Z with source separation; conservative foreground selection and ambiguity propagation; a strictly corroborated seven-point head-bow-only fallback; and bounded recovery of a previously stable label after one uncertain frame. The body geometry gates remain unchanged. Head-only body measurements are null, and its public label is SLOUCH or UNKNOWN.

| Check | Result |
|---|---|
| Python behavior/integration | **338 tests passed**: existing 237 plus 59 edge/scale/depth tests, 14 subject/metadata tests, 8 evaluation tests, 12 head-bow tests and 8 recovery tests |
| Frontend | **92 tests passed** in 10 files; strict TypeScript and production build passed. New diagnostics show the actual Z source, neck angle, foreground selection and head-only limitations |
| Fresh fixed-observation replay | **16/16** labels for original pixels and **16/16** for a 640×480/quality-70 browser-JPEG approximation, up from **9/16** before the correction. Original seven-image fixture is unchanged and still matches **7/7** |
| Every-native-frame probe | **16/16 final labels** from **1,920 actual CPU MediaPipe results**: fresh native instance per target, 75 neutral plus 45 target frames with 67 ms synthetic timestamps. All 16 personal baselines completed on neutral input. Real uncertain frames still abstain; this is repeated-still inference, not live-camera accuracy/FPS |
| Adversarial checks | Personal baseline pairing, target-only distance scaling, one-pixel perturbations, reversed detection order/world association, foreground occlusion, ambiguity-to-engine propagation, unreliable/missing/source-mismatched Z, old v1 profiles, strict seven-point face quality, hidden-shoulder GOOD/forward abstention and head-only settling output |
| Temporal checks | New labels require 600 ms. A single uncertain frame is UNKNOWN; recovery requires two matching reliable frames and a bounded deadline. Repeated/interleaved uncertainty, a conflicting candidate, absence, ambiguity, timestamp issues and reset clear the shortcut |
| Served application | Updated `start.ps1 -Vision` startup and **10 HTTP checks passed** on port 8000, including compiled head/depth diagnostics, default idle backend selection, strict controls/origin checks and blocked source-image/fixture/Python-file URLs |

The labels are filename annotations on supplied tuning images; stale GOOD overlays in screenshots are not truth. GOOD1/SLOUCH1 and GOOD2/SLOUCH2 belong to different people and use separate neutral references. The image centre approximates the camera principal point; keep camera/chair setup fixed and **recalibrate upright after this update** to populate new relative/Z/face fields. Geometric foreground selection does not establish identity. No physical webcam, Pi, GPU or new independent-person benchmark was exercised. See [the tuning workflow](../evaluation/pc_dataset.md) for exact commands and preserved intermediate reports.

## Previous PC camera demo mode with Python processing (24 October)

Default input remains the camera attached to the Python backend. The new Demo-only **PC camera mode** captures the browser computer's webcam and sends bounded JPEG frames to the same Python RTMPose-t and adapted desk classifier pipeline. Turning it off restores the prior backend camera profile, numeric calibration and running/idle state. The classifier thresholds are unchanged.

| Check | Result |
|---|---|
| Python suite | **237 tests passed**, including 18 browser-service tests, 18 PC-mode/API tests and 3 capture-provenance tests added to the existing 198 |
| Frontend suite | **88 tests passed** in 10 files, including 17 new browser-camera lifecycle cases. Strict TypeScript and production Vite build passed |
| Native JPEG transport probe | Real CPU MediaPipe received **39 JPEG frames** through the API WebSocket, reached **30-frame ready calibration**, reported `GOOD`, and restored the previous idle `python_backend` selection after disconnect. The input was a repeated supplied still image, with physical camera opening explicitly forbidden; this is not live-camera performance or accuracy evidence |
| Handoff and races | Exact index/view/preview/calibration restoration; native running versus idle; separate browser/native calibration persistence; model-loading restoration; late permission/activation/start responses; stale queued executor frames; global stop/workspace/simulation cancellation; shutdown; exclusive browser ownership; disconnected/expired lease recovery |
| Frame boundary | Same-origin WebSocket with a private subprotocol token, no token in URL/status/cache; JPEG byte/dimension checks before native decode, one frame awaiting inference ACK, no image/landmark recording or logs. PC transport goes to the configured local Python backend, never cloud AI |
| Classifier tuning replay | Existing frozen landmarks still match **7/7** supplied labels. These remain tuning samples, not an independent benchmark |
| Served app | **16 HTTP/WebSocket checks passed** across API port 8000 and Vite port 5173: dashboard, public input metadata, token absence, strict mode validation, foreign-origin write/socket rejection and absence of raw dataset/old worker assets. Vite returns its HTML fallback for missing asset URLs; production returns 404 |
| Setup | `start.ps1 -Vision` restarted the updated application successfully; `pip check` passed with explicit optional Pillow dependency |

Browser camera permission and an actual webcam/Pi/GPU were not exercised. Browser lifecycle tests use fake media/video/canvas/socket objects; the separate native probe uses real MediaPipe CPU inference on JPEGs. See [PC_CAMERA.md](PC_CAMERA.md) for the actual webcam demo procedure. The restored native pipeline is backend-managed and continues after dashboard navigation.

## Previous Python backend vision migration

Capture, native MediaPipe inference, calibration, geometry, posture labels and temporal stabilization now run in Python. React sends controls and renders backend results; the browser SDK, worker, WASM/model delivery and TypeScript classifier were removed. The direct backend camera service and standalone Pi adapter share `backend/vision/posture.py`.

| Check | Result |
|---|---|
| Python behavior and integration | **198 tests passed**, covering the existing engine/integrations, 87 shared-classifier/Pi tests, 21 camera/model/persistence tests and 14 vision API tests |
| Frontend controls and presentation | **71 tests passed** in 10 Vitest files; TypeScript and production build passed. Computational tests moved to Python rather than being left against an unused TS implementation |
| Migration equivalence | Archived accepted TypeScript and canonical Python matched **6,300 frame outputs** across 60 deterministic sequences, including front/side, upper/full, depth, occlusion, multiple people, view reset and jitter; numeric tolerance `1e-12` |
| Fixed-landmark tuning replay | Python CLI retains **7/7** supplied-label agreement using the one GOOD reference. The images are tuning samples, not held-out accuracy |
| Native camera-service probe | Actual CPU MediaPipe with an injected still-image camera matched **6/7**. Extreme `SLOUCH1` remained `UNKNOWN` because newly inferred shoulders were cropped/unreliable. Frames and FPS included a deliberate replay delay; this is not a camera/Pi performance benchmark |
| Resource and control behavior | Tests cover one capture owner, lazy startup, missing camera/model, loss/disconnect, calibration/view races, stale callbacks, mode/source handoff, optional preview, GPU initialization fallback, shutdown and atomic numeric calibration persistence |
| Privacy boundary | HTTP observations contain an empty landmark array and derived results only. Optional in-memory MJPEG needs explicit preview enablement; GET does not enable it. No raw image-upload route, recordings, frame/landmark logs or cloud camera inference were added |
| Native setup | Desktop MediaPipe **0.10.32**, OpenCV **5.0.0**, NumPy **2.5.4** installed in the application venv; `pip check` passed. The reused lite model matched its pinned SHA256 |
| Served application | **10 HTTP/WebSocket checks passed** on ports 8000 and 5173: Python vision status/runtime metadata, strict request validation, disabled preview, cross-origin rejection and removal/hiding of browser workers, WASM/models and dataset images. No physical camera was opened for these HTTP checks |
| Launcher and packaging | PowerShell parser and actual `start.ps1 -Vision` startup passed; app logs appeared in the terminal. Both base/authenticated Compose configurations validated. The updated container image was not built/run in this session |

No physical webcam, Raspberry Pi 5, Picamera2, GPU delegate or real actuators were exercised during this migration. CPU is the default; GPU support must be established on the actual package/driver/OS combination. A pre-existing headless service survives dashboard navigation; a camera explicitly started by the page is stopped on leave/hide. Configure `CALIBRATION_FILE` to restore a verified baseline for headless restarts, and perform the initial upright calibration deliberately.

Use `python -m evaluation.evaluate_pc_posture` for the current tuning report and [PC_CAMERA.md](PC_CAMERA.md) for setup and debug logs. The sections below record earlier implementations and do not describe the current runtime.

## Earlier seated PC webcam logic correction

The user's seven local screenshots reproduced the cropped-hip failure. The original independent IMAGE/0.6 extraction detected six poses, all rejected by the old hip gate; SLOUCH1 was missed by cold-start detection. Native MediaPipe 0.10.32 VIDEO/0.5 with the exact same lite model and 30 neutral warmup frames produced one pose on each of 30 repeated target frames for every image. These are repeated still-image probes, not independent video trials.

| Check | Result |
|---|---|
| Supplied-image classifier replay | **7/7 supplied labels matched** after tuning, using the single GOOD reference for calibration. All seven cases use upper-body tracking with out-of-frame hips. This is a tuning regression, not held-out accuracy |
| Frontend suite | **154 tests passed** in 12 files, including 53 geometry/calibration tests and 25 supplied-image/variation/provenance checks |
| Backend suite | **76 tests passed**; the allowlisted camera/server boundary is unchanged |
| Extra regression cases | Mirroring, one-pixel jitter, uniform size-only changes, optional hip visibility transitions, moderately uncertain edge shoulders, missing core points and brief/sustained calibration interruptions |
| Production build | Strict TypeScript and Vite build passed; the updated classic worker includes front upper-body logic and 0.5 MediaPipe tracking defaults |
| Updated served worker | Ports 8000 and 5173 both served the same **147,921-byte** compiled worker, SHA256 `7f83b4f129c03b14d11bd502b0cc101bd9bdd82bcd20ae4278b01e71d529d1c2`; classic parsing passed, dataset hashes were absent from app bundles, and production image/fixture URLs returned 404 |

Actual dataset points, image/model hashes, extraction settings and limitations are recorded in [the local tuning workflow](../evaluation/pc_dataset.md). The earlier JavaScript evaluator has been replaced by `python -m evaluation.evaluate_pc_posture`. Tests and replay do not establish generalization to unseen people or real-time transitions.

## Initial PC camera / MediaPipe checks

The browser-camera implementation was checked after the React migration on the same date:

| Check | Result |
|---|---|
| Python behavioral/integration suite | **76 tests passed**; includes strict PC metadata, source guards, fresh/stale observations, unknown/multiple-person inputs, no fake fallback, sustained warnings, session splitting and CSV/event/Influx provenance |
| React / TypeScript suite | **109 tests passed** in 11 Vitest files; includes 33 calibrated geometry/temporal classifier cases, metadata allowlist/bounds, fake-camera permission/worker/frame lifecycle, late startup cancellation, device loss, Stop, unmount and hidden-tab cleanup |
| Typecheck and production build | Strict TypeScript and Vite production build passed; the classic worker is built separately and model/WASM copied into `dist/vision/` |
| Dependency and model setup | Clean `npm ci` passed; source-absent Docker-style install prepared the official model and deferred worker bundling until source is available. This is a dependency-stage check, not a running-container test |
| Model integrity | Local and served model is **5,777,746 bytes**; SHA256 `59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a` matched |
| Classic worker compatibility | Both prepared and compiled **143,157-byte** worker artifacts parse as classic JavaScript via Node `vm.Script`; the pinned WASM loader's `importScripts` path is present |
| HTTP assets and live metadata | **21 checks passed** across production port 8000 and Vite port 5173: root, model, both WASM runtime/loader pairs, manifest hashes, WASM MIME type, worker, REST state and same-origin WebSocket metadata; raw source remains hidden in production |
| Mutation boundaries | Actual HTTP checks rejected a PC-source request containing frame fields with 422 on both origins, and foreign-origin writes with 403; the selected source was unchanged |
| Launcher | PowerShell parser passed; `start.ps1` launched the updated API with compiled dashboard successfully |
| Real webcam inference and visual review | **Not exercised**: no controllable browser was connected in this session. jsdom tests use fake camera/worker objects; they do not execute MediaPipe WASM, verify actual camera permissions, establish image accuracy or measure real FPS |

Run the [PC camera guide](PC_CAMERA.md) in a desktop browser to verify actual capture, model initialization, upright calibration, all posture labels, low light, cropped hips, multiple people and camera shutdown. The default source is simulated; selecting PC vision uses actual webcam labels with clearly labeled synthetic environment/ToF inputs. No real-world posture benchmark is claimed.

## Earlier React migration checks

| Check | Result |
|---|---|
| Node runtime | Official Node.js **24.22.1** Windows x64 archive downloaded; SHA256 matched the official `SHASUMS256.txt` entry |
| Frontend dependency installation | Clean `npm ci` passed; `npm ls --depth=0` reported the pinned dependencies without missing or extraneous packages |
| Frontend runtime advisories | `npm audit --omit=dev` reported zero known vulnerabilities on the verification date |
| Python behavioral/integration suite | **55 tests passed**, using isolated stores and controlled time |
| React behavior and validation suite | **47 tests passed** in 8 Vitest files: five-page navigation, native dialogs, session controls, demo scenarios, summaries, mode switching, unknown inputs, settings edits during polling, manual actuator requests, API errors, and schema validation |
| Production static boundary | Tests cover compiled HTML serving, HTTP 503 instructions when the build is absent, HTTP 404 for raw frontend source, and API availability without a frontend build |
| Frontend typecheck and production build | Strict TypeScript project build and Vite production build passed; compiled React pages and hashed assets generated |
| PowerShell launcher | Parser validation passed; actual `start.ps1 -Port 8011` detected changed source, rebuilt the dashboard, and served the application using an isolated test database |
| Production HTTP and live metadata | Root, three referenced compiled JS/CSS assets, `/docs`, `/openapi.json`, `/api/health` and `/api/state` returned HTTP 200; same-origin WebSocket received demo metadata |
| Runtime source isolation | Raw entry source, package manifest, `node_modules`, and legacy JavaScript/CSS paths returned HTTP 404 |
| Vite development proxy | Development server on port 5173 served the React entry; REST metadata, same-origin mutation validation, and WebSocket metadata passed through to the API on port 8000 |

The verified Node archive SHA256 is `d2046d28c2c3dcd211ac5145c0bf30e2047ef9dfb306693c8c6e2eccd8b95fa5`. The portable runtime is in ignored `.tools/`; it is a local verification aid rather than a committed dependency. Frontend dependency versions were checked against the official npm registry and locked in `frontend/package-lock.json`.

TypeScript 6.0.3 is pinned because it is supported by the chosen TypeScript ESLint parser. React Hook Form resolvers 5.9.2 is pinned because the initial resolvers 6 optional-peer graph conflicted with an upstream Effect dependency. The final lock installed successfully with default peer checks; no force or legacy-peer-dependency option was used.

## Earlier implementation checks

The previous prototype verification established the following baseline. The React migration does not imply these hardware or deployment checks were repeated:

| Check | Recorded result |
|---|---|
| Python syntax across backend, Pi adapters, infrastructure and evaluation | Passed |
| Backend dependency compatibility | `pip check` passed |
| Session persistence and reflection | Local HTTP flow ended/saved a simulated session, created a local summary with cloud consent off, then started a new session |
| ESP32 Node A firmware | PlatformIO build succeeded for `esp32dev` (historical; Node A has since been removed and the chair is the separate Smart Chair project) |
| ESP32 Node B firmware | PlatformIO build succeeded for `esp32dev` (historical; Node B is not part of the hardware, and its firmware has been removed) |
| Docker Compose | Base and authenticated configurations validated; backend lock resolved for Linux/Python 3.11 |
| Model asset | Official MediaPipe lite model downloaded and checked against its pinned SHA256 |

React behavior tests run in jsdom. These do not establish browser layout, mobile rendering, or a completed visual review. No connected browser was available for this migration, so a real browser pass remains necessary.

The Docker engine was stopped during the earlier implementation. The new Dockerfile builds the frontend in a Node stage and copies compiled assets into the Python runtime; the containers, live InfluxDB queries, and Grafana runtime still require deployment verification. MQTT behavior and external AI boundaries are tested with controlled adapters.

No physical ESP32/Pi sensor or actuator integration was exercised (the Pi hardware layer is covered only by fake-device unit tests; bench measurements belong in `../pi_hub/docs/BENCH_RESULTS.md`, which is empty), and real PC camera inference remains unverified in this session. Compiled firmware does not establish successful flashing, electrical behavior, sensor accuracy, camera inference speed, or physical latency. Follow [HARDWARE.md](HARDWARE.md), then collect actual results with [the evaluation protocol](../evaluation/README.md).

Re-run checks from the project root:

```sh
uv run --project backend --locked python -m unittest discover -s tests -v
uv run --project backend --locked pyright -p backend   # strict, must report 0 errors
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

The default demo produces clearly labeled synthetic readings. Its optional PC camera input is recorded separately from synthetic vision; the remaining demo sensors stay simulated. Neither mode contains claimed hardware benchmark results.
