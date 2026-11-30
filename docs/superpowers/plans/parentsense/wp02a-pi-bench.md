# WP02a Pi Bench Implementation Plan

> **For agentic workers:** this WP needs the physical Raspberry Pi with the DHT11, I2S mic, CSI camera, pan servo and buzzer attached. An agent can only help by reading logs a person pastes.

**Goal:** Measured numbers for every Pi part, so WP09 can decide whether the tier-2 detector fits and what posture FPS to expect.

**Architecture:** Use the existing throwaway bench in `pi_hub/` (`python -m bench check|sensors|run`, see `pi_hub/README.md`). Record only measured values in `pi_hub/docs/BENCH_RESULTS.md`.

**Tech Stack:** Raspberry Pi OS Trixie 64-bit, Python 3.13, the `pi_hub` venv (`uv venv --system-site-packages --python /usr/bin/python3`).

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §5.1 (tier FPS unmeasured), §11 Performance row, §13 step 1. Workspace `CLAUDE.md` section on `pi_hub/`.

**Owns:** `pi_hub/docs/BENCH_RESULTS.md` (workspace folder, not this repo), and a short summary in the PR for this repo: `docs/HARDWARE.md` "Measured on the bench" paragraph.

## Global Constraints

The index's Global Constraints apply. Write only measured values; leave a field empty if not measured. Stop the FocusGuard backend first (`pgrep -f "[.]venv/bin/python -m uvicorn"`, then `kill -INT`), because only one process may own the camera.

---

### Task 1: Hardware check

- [ ] **Step 1:** On the Pi, from `pi_hub/`, run `python -m bench check`. Expected: one line per part (`dht11`, `mic`, `camera`, `servo`, `buzzer`).
- [ ] **Step 2:** Paste the table into the `check` block of `BENCH_RESULTS.md`, with date, Pi model (`cat /proc/device-tree/model`), OS (`cat /etc/os-release`), camera resolution.

### Task 2: Sensors over 60 s

- [ ] **Step 1:** `python -m bench sensors --seconds 60` in a quiet room, then again while talking normally at the desk.
- [ ] **Step 2:** Record the DHT11 OK rate and mic dBFS min / median / max for both runs.

### Task 3: Posture performance

- [ ] **Step 1:** `python -m bench run` without `--stream` for 2 minutes, sitting at the desk; then with the pan tracker on.
- [ ] **Step 2:** Record FPS and inference ms (median and p95 if the tool prints them) for each mode, and `vcgencmd measure_temp` at the end.

### Task 4: Tier-2 headroom probe

- [ ] **Step 1:** While Task 3's run is going, note CPU use (`top -b -n 1 | head -15`).
- [ ] **Step 2:** Write one sentence in `BENCH_RESULTS.md`: the CPU left while posture runs, as measured. WP09 uses it to decide whether tier 2 is built in the MVP (spec §13.1 says only if there's headroom).

### Task 5: Report

- [ ] **Step 1:** Commit `BENCH_RESULTS.md` in the workspace, and in this repo add the measured lines to `docs/HARDWARE.md` under "Measured on the bench" with the date.
- [ ] **Step 2:** Commit `docs(hardware): record measured Pi bench results`.
