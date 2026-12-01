# ParentSense demo and acceptance walkthrough

## Start the local prototype

Install uv, Python 3.11+, and Node.js 24 LTS (24.15+). From `frontend/`, run `npm ci` and `npm run build`. Start the API from `backend/`:

```sh
uv run --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. FastAPI serves the Console build and saves samples and sessions in `backend/data/`. Set `FOCUSGUARD_DB` in `backend/.env` to choose a separate database for a clean demonstration. [Frontend development setup](../frontend/README.md)

The Console starts in clearly labeled **demo** mode. Its sensor readings and pose illustration are synthetic. The illustration is not a camera stream or evidence that a vision model ran. Real vision is a separate local camera process; keep its preview on the Raspberry Pi.

## Demonstrate the decision flow

The scenario lab is in development builds only (`npm --prefix frontend run dev`, then <http://127.0.0.1:5173>): open **Admin → Developer → Open the scenario lab**, and choose **Enable fast rules** when a short presentation needs shorter rule intervals. **Settings** and **Admin** show the effective values. Normal defaults intentionally require sustained violations, so do not interpret a short delay as a broken feature.

| Step | Action | Check |
|---|---|---|
| 1 | Choose a normal desk scenario. | Presence is detected, the session becomes active, desk readings appear, and history begins to accumulate. |
| 2 | Choose leaning in (forward lean). | After the configured posture duration a posture warning event appears and a warning event is recorded (and, in hardware mode, the buzzer beeps twice). |
| 3 | Choose slouch. | A sustained posture violation creates a warning. Switch briefly to normal and back to demonstrate that an isolated bad sample is insufficient. Leave slouch active to show the cooldown suppressing an alert every frame. |
| 4 | Choose **A noisy room** or **Feeling the heat**. | The noise or temperature component falls. Noise warnings use sustained noise readings. |
| 5 | Keep the session active for the shortened break interval. | Sitting and screen-break reminders are visible. Taking a break updates session timing. |
| 6 | Choose **Step away**. | Occupancy changes to `0` and the score disappears. The session pauses after the configured delay. |
| 7 | Choose **Camera disconnected** or **An uncertain pose**. | With simulated occupancy still `1`, fresh noise, temperature and humidity can supply a partial score at 65% coverage. The posture contribution is unavailable. |
| 8 | End the session. | Session history retains its duration, condition statistics, events, and summary. |

Use **Leaning to one side** to see `LEAN_LEFT_RIGHT` and **Chair movement** to see the x/y/z gyroscope change while the study conditions stay in the same score range. Demo readings are synthetic.

## Inspect history and privacy

Open **History**, select a completed session in the journal, and inspect its summary. Without configured AI credentials the prototype generates an explicit local explanation. With the optional provider configured, the server sends only structured session aggregates; camera frames, landmark streams, and audio are not part of that request. A failed provider request must not interrupt current monitoring.

The **History** charts show the score and coverage, posture, temperature, humidity, noise, warnings and events, and sensor details (occupancy, gyroscope, camera speed) for Last hour / Today / 7 days. Export telemetry or session statistics to check the recorded values, units, timestamps, and score version. History fills as observations arrive.

Open **Desk & sensors** to inspect each part's status, freshness, error and fix hint (chair, DHT11, microphone, camera, servo, buzzer, cloud link). Demo mode can exercise application rules without a running broker. A diagram is not proof that a broker or sensor is connected; use the reported connection state and actual incoming hardware data for that claim.

## Switch to real hardware

Follow [HARDWARE.md](HARDWARE.md) for the wiring and Raspberry Pi requirements. On the Pi the backend itself runs the camera, DHT11, microphone, buzzer and pan servo (Raspberry Pi OS Trixie, Python 3.13, `--extra vision --extra hardware`) and requires the downloaded desk vision models (`python -m backend.vision.model --download`). Its preview stays local. Useful entry points are:

```sh
python infrastructure/setup.py
docker compose --env-file infrastructure/.env -f infrastructure/compose.yaml up --build -d
```

The Smart Chair firmware and its Pi bridge are built and run from the [Smart Chair repository](https://github.com/Okumans/chair) (see its README); In hardware mode FocusGuard consumes it through `chair_mqtt.ChairClient` once `CHAIR_ENABLED=true` and the `CHAIR_*` settings are set (see the hardware guide). Run the backend on the Pi as described in the hardware guide; there is no separate gateway process (the former `raspberry_pi/` gateway was removed).

The local stack exposes the app at port 8000 and InfluxDB at port 8086. Show historical monitoring on the Console's My history page; it reads SQLite, and InfluxDB only receives a copy. Broker/API ports initially bind to loopback; follow the guide's authenticated LAN setup before exposing the broker. Start the broker only if you want system events published, then run the backend in hardware mode. Keep broker credentials out of committed files.

Switch to **hardware** mode before evaluating real devices. Confirm each source reports fresh data. Then repeat steps 1–8 above with a seated participant, deliberate posture changes, and actual departure from the chair. Observe the physical buzzer as well as the Console event, and watch the camera follow you while posture reads `UNKNOWN` until it settles.

Unplug the camera for a failure case. Verify the vision source becomes unavailable after the configured freshness interval, existing posture stops influencing warnings, and independent environment sensing continues. Disconnect the Internet or leave the AI provider unconfigured; local rules must remain usable. Unplug the DHT11 or microphone and verify its reading becomes unavailable (and its `hardware.parts` status shows the failure) instead of remaining silently current.

## Demonstrate the ParentSense loop

This needs the deployed cloud (see [`cloud/infra/README.md`](../cloud/infra/README.md)) and a desk with its IoT certificate in `PARENTSENSE_CERT_DIR` and `PARENTSENSE_ENABLED=true`, `PARENTSENSE_CLOUD_ENABLED=true`, `PARENTSENSE_THING_NAME` and `PARENTSENSE_IOT_ENDPOINT` in `backend/.env` ([settings](../backend/API.md)). The Portal is at the Terraform output `portal_url`. Screen IDs are from [`ParentSense_User_Flows.md`](ParentSense_User_Flows.md).

| Step | Who and where | Action | Check |
|---|---|---|---|
| 1 | Guardian, Portal | Sign up, create the household and add the student (P-00, P-01) | The Portal offers **Pair a desk** |
| 2 | Guardian, Console | Open the Console, set the PIN; the desk shows a pairing code (C-00) | The code counts down from 10 min |
| 3 | Guardian, Portal | Enter the code, pick the student, review the family rules and choose a persona (P-02, P-03) | Console: "Paired with *household*"; Portal: rules applied on the desk |
| 4 | Guardian, Portal | Create a homework assignment starting now, hand-in by photo (P-05) | The Console shows it under **Up next** (C-01) |
| 5 | Student, Console | Open it and **Start** (C-02, C-03) | The ledger bar starts; demo mode and engine settings are locked |
| 6 | Student, desk | Hold a phone in view, or wait for a spot check | A check runs; with `ai_images` on, the verdict comes back from the cloud and lands in the ledger. Two agreeing off-task verdicts sound the buzzer when the family turned it on |
| 7 | Guardian, Portal | Open the live view; tap **Peek**, then **Nudge** (P-07) | Peek adds a verdict; Nudge chirps and shows the message on the Console; both are acknowledged |
| 8 | Student, Console | **Hand in**, photograph the page, confirm it (C-05, C-06, C-09) | The page uploads; the hand-in check returns a verdict to the desk |
| 9 | Guardian, Portal | Open the report (P-08) | Ledger, timeline, hand-in page and verdict, and a narrative in the chosen persona (a fixed template if Gemini is unavailable) |
| 10 | Guardian, Portal | **Accept** or **Ask for a redo** | The Console shows the decision |

Turn off the Pi's network during step 5 or 6 to show the offline case: the desk keeps running, checks become unverified, and the outbox delivers the backlog when the network returns.

## Automated software verification

From the repository root, run the test suite:

```sh
uv run --project backend --locked python -m unittest discover -s tests -v
```

The deterministic tests use an isolated store and explicit timestamps. They target behavior such as duration filtering, cooldowns, sensor freshness, session timing, score bounds, manual controls, privacy boundaries, and input validation. Consult the actual test output for the final coverage and pass count.

## Gather project evidence

Record actual data before claiming quantitative results. Use [evaluation/README.md](../evaluation/README.md) and its tooling. At a minimum, report the five-class confusion matrix and accuracy/F1, FPS on the exact Raspberry Pi/camera/model configuration, and detection-to-physical-actuation latency over multiple trials, timed with an external observer (for example a phone video of the violation and the beep). Include sample counts and at least one failure case. The former `evaluation/latency_capture.py` was removed with the gateway and nothing in the repository measures actuation latency. Put hardware measurements in `../pi_hub/docs/BENCH_RESULTS.md`; no figures are quoted here.

For a five-minute video, allocate roughly 30 seconds to the problem, 45 seconds to hardware, 45 seconds to architecture, 90 seconds to sensor/vision/actuator scenarios, 45 seconds to historical views, 25 seconds to session interpretation, and 20 seconds to measured results, limitations, and SDG 3/4/9 motivations. The source design also calls for a commercial comparison; research current products and cite the evidence rather than asserting that no comparable products exist.

The final presentation should distinguish: the runnable local software demo, configured external integrations, and measurements obtained from the assembled desk. See [REQUIREMENTS.md](REQUIREMENTS.md) for the scope mapping and remaining stretch features.

## Reset the desk between runs

To pair the desk again from scratch (new pairing code, and optionally a new Console PIN), follow [RESET_DESK.md](RESET_DESK.md). The order matters: the cloud record and the settings Shadow are cleared before the Pi.
