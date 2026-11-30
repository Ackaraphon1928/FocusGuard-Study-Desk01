# WP02b Posture Model Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The vision service talks to any posture model through one contract (spec §5.0), so `posture_lab` models can replace MediaPipe by configuration, and the pan tracker no longer depends on MediaPipe landmarks.

**Architecture:** A `PostureModel` protocol returns a `PosturePrediction` per frame. Today's pipeline (MediaPipe landmarks → calibration → `backend/vision/posture.py` rules → temporal filter) is wrapped as `MediaPipePostureModel` with identical output. `VisionService` and `PanTracker` consume only the prediction. `POSTURE_MODEL` (env, default `mediapipe`) picks the model from a registry.

**Tech Stack:** Python, numpy, MediaPipe Tasks (existing), pyright strict, unittest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §5.0 (contract, degradation table, rules). Code: `backend/vision/service.py`, `backend/vision/posture.py`, `backend/vision/pan_subject.py`, `backend/vision/subject.py`, `backend/vision/tracker.py`, `posture_lab/classifiers/base.py` (the `Prediction` it extends).

**Owns:** `backend/vision/contract.py`, `backend/vision/models_registry.py`, `backend/vision/mediapipe_model.py`, `backend/vision/service.py`, `backend/vision/tracker.py`, `backend/vision/pan_subject.py`, `backend/config.py` (`POSTURE_MODEL` only), tests listed below.

**Checks:** full backend suite (including `tests/test_engine_golden.py` unchanged and every `test_hw_*`/`test_vision*` test), pyright 0 errors; on the Pi, a 2-minute run with the same FPS as WP02a's measurement (± noise), recorded in the PR.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- **No behaviour change** with `POSTURE_MODEL=mediapipe`: same labels, confidences, calibration, preview skeleton, pan behaviour. Don't regenerate the engine golden fixture.
- Low confidence → `UNKNOWN`; posture is `UNKNOWN` while the camera moves (unchanged).
- Keypoints never leave the process (unchanged privacy boundary).

## Review Focus

- A model without `person_box` and `keypoints` (a whole-frame classifier from `posture_lab`) must still run: presence uses `person_detected`, the pan tracker turns off with a logged reason instead of crashing. Pinned in Task 3.

---

### Task 1: The contract

**Files:**
- Create: `backend/vision/contract.py`
- Test: `tests/test_vision_contract.py`

**Interfaces:**
- Produces (exact names from §5.0):
  - `Box = tuple[float, float, float, float]` (normalised `x0, y0, x1, y1` in 0–1), `Point = tuple[float, float]` (normalised)
  - `@dataclass(frozen=True) class PosturePrediction`: `label: PostureLabel`, `confidence: float`, `person_detected: bool`, `person_count: int`, `person_box: Box | None`, `keypoints: Mapping[str, Point] | None`, `calibrating: bool`, `model: str`
  - `class PostureModel(Protocol)`: `name: str`, `capabilities: frozenset[Literal["person_box", "keypoints", "calibration"]]`, `def predict(self, frame: BGRImage) -> PosturePrediction`, `def close(self) -> None`; optional calibration methods `def start_calibration(self) -> None` and `def calibration_status(self) -> CalibrationStatus` only when `"calibration" in capabilities`
  - `def validate_prediction(p: PosturePrediction, model: PostureModel) -> PosturePrediction`: raises `ValueError` if `label` isn't one of the six, if `confidence` isn't in 0–1, or if a field is set that the model's capabilities don't declare; and downgrades `label` to `UNKNOWN` when `confidence < settings.confidence_min` is applied later by the engine (not here)

- [ ] **Step 1: Write the failing tests**: `test_rejects_unknown_label` (`label="BAD"` raises), `test_rejects_undeclared_box` (a model with empty capabilities returning a `person_box` raises), `test_accepts_minimum_prediction` (`GOOD, 0.9, True, 1, None, None, False, "fake"` passes for a model with no capabilities).
- [ ] **Step 2: Run** `uv run --project backend --locked python -m unittest tests.test_vision_contract -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `contract.py`.
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(vision): add the posture model contract`

### Task 2: Wrap today's MediaPipe pipeline

**Files:**
- Create: `backend/vision/mediapipe_model.py`, `backend/vision/models_registry.py`
- Modify: `backend/vision/service.py` (the worker calls `model.predict(frame)` instead of detecting, selecting the subject and classifying inline), `backend/config.py`
- Test: `tests/test_vision_mediapipe_model.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `class MediaPipePostureModel` (capabilities `{"person_box", "keypoints", "calibration"}`; `person_box` from the selected subject's landmark extent; `keypoints` with at least `left_wrist, right_wrist, left_shoulder, right_shoulder, nose` in normalised coordinates). `def build_posture_model(name: str, *, view: str, delegate: str) -> PostureModel` in `models_registry.py`, raising `ValueError` for an unknown name. `POSTURE_MODEL` read in `backend/config.py`, default `"mediapipe"`.

- [ ] **Step 1: Write the failing tests**: with a fake `PoseInference` that returns canned landmarks (reuse the fixtures behind today's posture tests), `MediaPipePostureModel.predict()` returns the same label and confidence that today's inline pipeline produced for the same frames (`test_same_labels_as_inline_pipeline`); two people → `person_count == 2`; no landmarks → `person_detected is False` and `label == "NO_PERSON"`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the adapter by moving, not rewriting, the existing subject selection, calibration and classifier calls into it.
- [ ] **Step 4: Run** the full backend suite (golden test unchanged) and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `refactor(vision): run MediaPipe behind the posture model contract`

### Task 3: Pan tracker on the contract

**Files:**
- Modify: `backend/vision/tracker.py`, `backend/vision/pan_subject.py` (keep the landmark helpers only inside the MediaPipe adapter), `backend/vision/service.py`
- Test: `tests/test_hw_tracker.py` (extend), `tests/test_vision_contract.py` (extend)

**Interfaces:**
- Produces: `def subject_center_x(prediction: PosturePrediction) -> float | None` (centre of `person_box`, else the shoulder midpoint from `keypoints`, else `None`); `PanTracker.update(...)` takes that value. When the model has neither capability, the service doesn't start the tracker and logs `pan tracking off: posture model <name> has no person_box or keypoints`.

- [ ] **Step 1: Write the failing tests**: `test_center_from_box` (box `(0.2, 0, 0.6, 1)` → `0.4`); `test_center_from_shoulders` (no box, shoulders at x 0.3 and 0.5 → `0.4`); `test_no_capability_disables_tracking` (a fake model with empty capabilities: the service runs, `tracker_state` reports off, no servo calls).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the backend suite and pyright. Expected: PASS. Then on the Pi: 2 minutes of tracking; note FPS and that the camera still follows (human check).
- [ ] **Step 5: Commit** `refactor(vision): drive the pan tracker from the posture prediction`
