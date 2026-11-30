# WP10 Hand-in and Evidence Photos Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The student hands in homework as a desk photo or as "mark as done", the cloud checks the photo and the guardian accepts or asks for a redo; during assignments the desk keeps evidence photos of the moments the guardian turned on, shows each one to the student, and lets the student dispute it.

**Architecture:** Edge: `backend/parentsense/handin/` (capture mode, page crop, face rejection, a disk upload queue shared with evidence photos) and `backend/parentsense/evidence/` (episode capture, rate limits, notice, dispute). Uploads use presigned S3 PUT URLs from the device API. Cloud: device routes in `device/` (presign, submit, mark-done result, evidence metadata), a hand-in Lambda (`handin/`) on the S3 event that calls Bedrock and publishes `handin/result`, and Portal routes for evidence. **File upload, PDF rendering and the reuse check are Later** (spec §13.1): `file` is rejected with 422 in the MVP.

**Tech Stack:** Python, OpenCV (contours, Haar face cascade bundled with OpenCV), httpx, boto3 (S3 presign, Bedrock Converse, iot-data), moto, React (Console and Portal screens), pyright strict, unittest, vitest.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §6.4, §6.7, §8.3 (evidence photos, hand-ins: S3 30-day TTL, Pi copy deleted), §9.2 (`handins`, `submit`, `evidence`, `dispute`), §3.2 (`HANDIN_PENDING`, `SUBMITTED`, late window). Flows: Flow 5 (hand-in and decision), D10 (Redo note), D25 (evidence photos). Screens: C-05, C-06, C-08, C-09, C-10 (photo list), P-08 (hand-in area, evidence in the timeline). Wireframes: boards `C05-C06-Handin`, `C07-C08-Handin` (C-08 only), `C09-Handin-States`, `C09-Dark`, `C19-Evidence` (notice, dispute and the C-10 photo list), `P08-Report`, `P08-Evidence` at https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ.

**Owns:** `backend/parentsense/{handin,evidence,uploads}/**`, `backend/parentsense/api.py` (the routes below), `frontend/openapi.json` + `frontend/src/client/**`, `frontend/src/pages/{HandinPage,HandinCapturePage}.tsx`, `frontend/src/components/assignments/EvidenceNotice.tsx`, the C-10 photo list in `GuardianViewPage.tsx`, `cloud/src/parentsense_cloud/{handin}/**`, the handin/evidence routes in `cloud/src/parentsense_cloud/device/` and `portal/routes_evidence.py`, `portal/src/components/{HandinPanel,EvidenceStrip}.tsx`, matching tests.

**Depends on:** WP03, WP04, WP07 (device client, Shadow decisions, `handin/result` subscription), WP08 (P-08 page), WP06 (repositories). WP09 for off-task episodes (evidence `off_task`); `posture` evidence works without WP09.

**Checks:** backend suite and pyright, cloud suite and pyright, Console and Portal checks; on the Pi (human): one homework hand-in by photo end to end and one evidence photo with a dispute, recorded in the PR without the images.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Hand-in photos and evidence photos are the only images that are written to the Pi's disk, and only in the upload queue (`<data_dir>/parentsense/queue/`, mode `0700`); each file is deleted right after its upload succeeds. Nothing else from the camera is written.
- Evidence photos: assignments only, never while `PAUSED`, never in capture mode, never in self time; one per episode; at most one per kind every 5 min and 20 per assignment; only for the kinds turned on in `evidence_photos`, read at the start of the assignment (changes apply from the next one).
- Evidence `off_task` triggers on a ledger off-task episode (`PHONE_IN_USE`, `HEAD_DOWN`, `OTHER` verdict); `posture` triggers on a `POSTURE_WARNING` or `LEAN_WARNING` event. The photo is the full frame of the confirming moment (spec §6.7), JPEG quality 70, long side ≤ 1280 px, ≤ 512 KB.
- Hand-in photo: largest 4-point contour covering ≥ 20 % of the frame, perspective-corrected, long side ≤ 2000 px, ≤ 10 MB; a detected face in the crop → reject with "Move the page into the frame".
- Upload size limits come from the API's `max_bytes`; S3 keys are `handins/<household>/<assignment>/<handin_id>/<name>` and `evidence/<household>/<assignment>/<evidence_id>.jpg`.
- Copy strings come from the wireframe boards. The evidence notice: "Photo saved for your guardian: phone in use" with **That's not right**.

## Review Focus

Pinned here: index item 5 (two Hand in taps, Task 2). Also:

- **Upload fails mid-way** (Wi-Fi drops): the assignment stays `HANDIN_PENDING`, the queue retries with backoff, the Console shows "Couldn't upload. Retrying." with **Retry now** and, if allowed, **Mark as done instead**. Pinned in Task 3.
- **The hand-in result arrives after the student pressed Cancel hand-in**: the result is stored in the cloud but the edge ignores it for a `SCHEDULED`/`ACTIVE` assignment (it only applies to `HANDIN_PENDING`). Pinned in Task 3.
- **Late hand-in past the 24 h window**: the API rejects it with 409 "The late window has closed." Pinned in Task 2.

---

### Task 1: Freeze the local hand-in and evidence API

**Files:**
- Modify: `backend/parentsense/views.py`, `backend/parentsense/api.py`, `frontend/openapi.json`, `frontend/src/client/**`
- Test: `tests/test_ps_api_contract.py` (extend)

**Interfaces:**
- Produces routes (operation ids): `POST /api/assignments/{id}/handin` (`beginHandin`, body `{method}`) → `HandinView`; `DELETE /api/assignments/{id}/handin` (`cancelHandin`); `POST /api/handin/{handin_id}/capture` (`captureHandinPage`) → `HandinView` with a new page; `GET /api/handin/{handin_id}/pages/{n}` (`getHandinPage`, `image/jpeg`, the local review image; only while `HANDIN_PENDING` and only from the Console); `DELETE /api/handin/{handin_id}/pages/{n}` (`deleteHandinPage`); `POST /api/handin/{handin_id}/submit` (`submitHandin`, body `{note?, link?}`) → `HandinView`; `GET /api/handin/{handin_id}` (`getHandin`); `GET /api/handin/preview` (`getHandinPreview`, `image/jpeg`, the capture-mode preview); `GET /api/evidence` (`listEvidence`, current assignment) → `list[EvidenceView]`; `GET /api/evidence/{evidence_id}/image` (`getEvidenceImage`, served while still queued; afterwards 410); `POST /api/evidence/{evidence_id}/dispute` (`disputeEvidence`, body `{note ≤ 140}`).
- `HandinView`: `handin_id`, `assignment_id`, `method: HandinMethod`, `pages: int`, `status: Literal["capturing", "queued", "uploading", "checking", "failed", "done"]`, `error: str | None`, `verdict: HandinVerdict | None`. `EvidenceView`: `EvidencePhoto` + `uploaded: bool`.
- Handlers return 501 in this task.

- [ ] **Step 1: Write the failing test**: every operation id above is in the exported document with its response schema.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement**; regenerate the Console client.
- [ ] **Step 4: Run** the backend suite and the Console typecheck. Expected: PASS.
- [ ] **Step 5: Commit** `feat(handin): freeze the local hand-in and evidence API`

### Task 2: Capture mode, page crop and the hand-in state

**Files:**
- Create: `backend/parentsense/handin/{__init__,capture,page,manager}.py`
- Modify: `backend/parentsense/lock.py` (the capture-mode preview is allowed during the lock), `backend/hardware_runtime.py` (a `hold_home()` / `release()` pair on the pan tracker)
- Test: `tests/test_ps_handin.py`, `tests/test_ps_page.py`

**Interfaces:**
- Produces: `def find_page(frame: BGRImage) -> PageCrop | None` (`PageCrop(image: BGRImage, corners: tuple[Point, Point, Point, Point])`), `def has_face(image: BGRImage) -> bool` (OpenCV `haarcascade_frontalface_default.xml`, `minSize` 60 px); `class HandinManager` with `begin(assignment_id, method, now) -> HandinView` (calls `AssignmentManager.begin_handin`, enters capture mode for `photo`: pan tracking holds home, the ledger stops at this moment), `capture(handin_id, frame, now) -> HandinView` (raises `PageRejected("Move the page into the frame")` on a face or no page; at most 5 pages), `submit(handin_id, note, link, now)`, `cancel(assignment_id, now)` (back to the previous state via `cancel_handin`, capture mode off, pages deleted).

- [ ] **Step 1: Write the failing tests**:
  - `test_find_page` on a synthetic frame with a white quadrilateral at 40 % area → corners within 5 px; a frame with no quadrilateral → `None`.
  - `test_face_rejected`: `HandinManager` takes the detector as `face_detector: Callable[[BGRImage], bool] = has_face`; with a detector returning `True` → `PageRejected`. `test_has_face_blank`: `has_face` on a plain white page → `False`. (No face image is checked into the repo.)
  - `test_double_handin` (index Review Focus 5): two `begin` calls for the same assignment → the second raises `AssignmentConflict` (409 through the API), one transition to `HANDIN_PENDING`.
  - `test_late_window_closed` (Review Focus): `allow_late` homework, `begin` at `due_by + 25 h` → 409 "The late window has closed."
  - `test_file_method_rejected`: `method=file` → 422 "File hand-in arrives in a later update".
  - `test_cancel_returns`: begin then cancel from `ACTIVE` → `ACTIVE`, pan tracking released.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(handin): capture and crop homework pages at the desk`

### Task 3: Upload queue, submit and the result

**Files:**
- Create: `backend/parentsense/uploads/{__init__,queue}.py`, `backend/parentsense/handin/sync.py`
- Modify: `backend/parentsense/runtime.py` (start the queue worker; subscribe to `handin/result`)
- Test: `tests/test_ps_uploads.py`

**Interfaces:**
- Produces: `class UploadQueue` with `__init__(self, root: Path, client: AuthenticatedClient, thing_id: str)`, `put(self, item: UploadItem) -> None` (writes the file with mode `0600` and a JSON sidecar), `run_once(self, now: datetime) -> int` (for each item: ask for a presigned URL if it has none, PUT with `Content-Length`, then call the item's `after` step, delete the file; on error keep it with `next_try = now + min(2**tries, 300) s`), `pending(self) -> list[UploadItem]`. `UploadItem(kind: Literal["handin", "evidence"], ref: str, path: Path, …)`. `HandinSync.submit(view)`: `createHandin` → upload pages → `submitHandin` (generated device client); `mark_done` → `createHandin` with no files, the cloud publishes the result at once. `HandinSync.on_result(msg: HandinResultMessage, now)`: only for an assignment in `HANDIN_PENDING` with that `handin_id` → `manager.handin_recorded`; otherwise logged and ignored.

- [ ] **Step 1: Write the failing tests** (httpx `MockTransport` for S3 and the device API):
  - `test_upload_then_delete`: a queued page is PUT, `submitHandin` is called, the file is gone.
  - `test_upload_failure_retries` (Review Focus): the PUT fails → the file stays, `HandinView.status == "failed"` with `error` "Couldn't upload. Retrying.", the assignment stays `HANDIN_PENDING`; the next `run_once` after the backoff succeeds.
  - `test_result_after_cancel` (Review Focus): `on_result` for an assignment that is back in `ACTIVE` → no transition.
  - `test_result_submitted`: `on_result` while `HANDIN_PENDING` → `SUBMITTED`, `HandinView.verdict` set.
  - `test_mark_done`: no upload, `createHandin` with `method=mark_done`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(handin): upload hand-ins through a retrying disk queue`

### Task 4: Hand-in in the cloud

**Files:**
- Create: `cloud/src/parentsense_cloud/handin/{__init__,handler,bedrock,prompt}.py`, `cloud/src/parentsense_cloud/device/routes_handin.py`
- Test: `cloud/tests/test_handin.py`

**Interfaces:**
- Produces: `createHandin` (assignment must belong to the device and be `HANDIN_PENDING` in the cloud's latest state or within the late window; `file` → 422; returns presigned PUTs for `handins/...` with `max_bytes` 10 485 760 and `Content-Type` fixed; `mark_done` → writes a `HandinVerdict(completion=SELF_REPORTED, method=mark_done, …)` and publishes `HandinResultMessage` on `handin/result` immediately); `submitHandin` → 202 `CHECKING`; `handin.handler.handler(event)` on S3 `ObjectCreated` under `handins/`: waits until all expected pages exist (count stored at create), calls Bedrock Converse with the pages and a text block (assignment title, subject, work type), a forced tool `report_handin` whose schema is the §6.4 verdict without `handin_id`/`method`/`reuse_suspected`/`late`, `temperature 0`; invalid output → `completion: UNCLEAR, confidence: 0`; sets `late = submitted_at > due_by`, `reuse_suspected = false` (reuse check Later); writes `handins`, adds a `timeline` item, publishes the result.

- [ ] **Step 1: Write the failing tests** (moto S3/DynamoDB, stubbed Bedrock and iot-data):
  - `test_presign_limits`: the returned URL's policy enforces `Content-Type: image/jpeg`; two pages → two URLs.
  - `test_mark_done_publishes_now`: `handin/result` published with `completion == "SELF_REPORTED"`.
  - `test_waits_for_all_pages`: first S3 event of two → no Bedrock call; second → one call.
  - `test_invalid_model_output`: prose → `UNCLEAR`, still published.
  - `test_late_flag`: submitted 1 h after `due_by` → `late is True`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the cloud suite and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): check hand-in photos and publish the result`

### Task 5: Evidence photos on the edge

**Files:**
- Create: `backend/parentsense/evidence/{__init__,capture}.py`
- Modify: `backend/parentsense/runtime.py` (hook ledger episodes and warning events), `backend/parentsense/api.py` (`listEvidence`, `getEvidenceImage`, `disputeEvidence`)
- Test: `tests/test_ps_evidence.py`

**Interfaces:**
- Produces: `class EvidenceCapture` with `__init__(self, *, rules_at_start: Callable[[], EvidencePhotoRules], frames: Callable[[], BGRImage | None], queue: UploadQueue, notify: Callable[[EvidencePhoto], None])`, `on_episode(self, assignment: Assignment, label: ActivityLabel, now: datetime) -> EvidencePhoto | None`, `on_warning(self, assignment: Assignment, event: EventRecord, now: datetime) -> EvidencePhoto | None`, `dispute(self, evidence_id: str, note: str, now: datetime) -> EvidencePhoto`. Upload step: `createEvidence` → PUT → delete; a dispute made after upload calls `disputeEvidence` on the device API; before upload it is sent with the metadata.
- `notify` adds the photo to `GET /api/evidence` and to the Console notice (shown 8 s).

- [ ] **Step 1: Write the failing tests**:
  - `test_kind_off_no_photo`: `off_task` off → `on_episode` returns `None` and queues nothing.
  - `test_rate_limits`: two `PHONE_IN_USE` episodes 2 min apart → one photo; 6 min apart → two; the 21st in one assignment → `None`.
  - `test_never_when_paused_or_capturing`.
  - `test_rules_fixed_at_start`: turning `posture` on mid-assignment doesn't produce posture photos until the next assignment.
  - `test_dispute_before_upload`: the `createEvidence` call carries `disputed: true` and the note.
  - `test_file_deleted_after_upload`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** tests and pyright. Expected: PASS.
- [ ] **Step 5: Commit** `feat(evidence): keep evidence photos the guardian turned on, with a dispute`

### Task 6: Evidence in the cloud and the Portal

**Files:**
- Create: `cloud/src/parentsense_cloud/device/routes_evidence.py`, `cloud/src/parentsense_cloud/portal/routes_evidence.py`, `portal/src/components/{HandinPanel,EvidenceStrip}.tsx`
- Modify: `portal/src/pages/ReportPage.tsx`, `cloud/src/parentsense_cloud/portal/routes_assignments.py` (`decideHandin` stores the decision on the `handins` item too)
- Test: `cloud/tests/test_evidence.py`, `portal/src/components/HandinPanel.test.tsx`, `portal/src/components/EvidenceStrip.test.tsx`

**Interfaces:**
- Produces: `createEvidence` (403 when that kind is off in the device's family rules; presigned PUT `max_bytes` 524 288; writes the `evidence` item), `disputeEvidence`, Portal `listEvidence` (with presigned GET URLs, 10 min), `deleteEvidence` (deletes the S3 object and the item, audit entry). `getReport.evidence` filled. Portal `HandinPanel` (image(s) by presigned GET, evidence strength "AI-checked photo" / "Self-reported", completion, confidence, the model's evidence sentence, late chip) and `EvidenceStrip` (timeline markers; a disputed photo shows "Disputed: <note>").

- [ ] **Step 1: Write the failing tests**: `createEvidence` for `posture` while it's off → 403; `listEvidence` returns URLs that point at `evidence/<household>/...`; `deleteEvidence` removes the object; `HandinPanel` with `completion: MOSTLY, confidence: 0.82, method: photo` renders "AI-checked photo" and "Mostly complete (0.82)"; `mark_done` renders "Self-reported"; `EvidenceStrip` shows "Disputed: it's a calculator".
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the cloud and Portal checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cloud): store evidence photos and show hand-ins and evidence in the report`

### Task 7: Console hand-in screens and the evidence notice

**Files:**
- Create: `frontend/src/pages/HandinPage.tsx` (C-05 method choice, C-08 mark as done, C-09 status), `frontend/src/pages/HandinCapturePage.tsx` (C-06), `frontend/src/components/assignments/EvidenceNotice.tsx`
- Modify: `frontend/src/pages/AssignmentPage.tsx` (enable **Hand in**), `frontend/src/pages/GuardianViewPage.tsx` (photo list), `frontend/src/App.tsx` (routes `/assignments/:id/handin`, `/assignments/:id/handin/capture`)
- Test: matching `*.test.tsx`

**Interfaces:**
- Consumes: Task 1's generated hooks.
- Produces: C-05 lists the allowed methods with their evidence strength and preselects `handin_default`; C-06 shows `getHandinPreview` refreshed every 500 ms, **Capture**, the review image with **Retake** / **Use photo**, **Add page** (≤ 5); C-08 note and link fields with "This shows as self-reported"; C-09 statuses `queued` / `uploading` / `checking` / `failed` (Retry now, Mark as done instead when allowed) / `done` with the verdict and, after a decision, "Accepted" or "Redo by 19:00: <note>"; `EvidenceNotice` for 8 s with **That's not right** opening a note field.

- [ ] **Step 1: Write the failing tests**: C-05 with methods `["photo", "mark_done"]` and default `photo` has photo selected; a `PageRejected` 422 shows "Move the page into the frame" inline; C-09 `failed` shows both actions; a REDO decision shows "Redo by 19:00: Show the working for Q5"; the notice shows "Photo saved for your guardian: phone in use" and the dispute POSTs `{note}`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the Console checks and take screenshots (light, dark, 1280, 390). Then on the Pi (human): hand in a printed page by photo, see the verdict on P-08, press Redo with a note, see it on the Console; trigger one evidence photo and dispute it. Record the steps and outcomes in the PR, no images. That's milestone **M3** with WP09.
- [ ] **Step 5: Commit** `feat(console): hand in homework and show evidence photos to the student`
