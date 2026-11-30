# WP04 Console Assignment Screens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Student Console shows, starts, runs and finishes assignments, explains what the guardian sees, and gates Admin with the PIN.

**Architecture:** New pages and components in the existing Console (`frontend/`), using only the generated client from WP03 Task 1 (`listAssignments`, `startAssignment`, …) wrapped in `src/lib/queries.ts` hooks. Polling at 1 s while an assignment is running (same as `/api/state`), 10 s otherwise. Existing design-system components in `src/components/console/` are reused; new ones are `LedgerBar`, `StateChip`, `LockBanner`, `AssignmentCard`.

**Tech Stack:** React 19, TypeScript strict, TanStack Query 5, React Router, Tailwind 4 tokens, vitest + Testing Library.

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §3.1–§3.3, §6.5 (report rows for C-13), §8.1, §8.4, §9.6. Flows: `docs/ParentSense_User_Flows.md` Flow 1 (C-00), Flow 3 (study block), D11–D18, D23, D28; screen inventory C-00, C-01, C-02, C-03, C-04, C-10, C-12, C-13. Wireframes: boards `C00-Setup`, `C01-Home`, `C02-Detail`, `Main` and `C03-Elementary` (C-03), `C04-Paused`, `C10-GuardianView`, `C11-C12-Settings`, `C13-Finished` at https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ (copy text from the boards). Redesign rules: `docs/superpowers/plans/2026-11-30-student-console-redesign.md` "Rules" 1–12.

**Owns:** `frontend/src/pages/{SetupPage,AssignmentPage,GuardianViewPage}.tsx`, `frontend/src/pages/HomePage.tsx`, `frontend/src/pages/AdminPage.tsx` (PIN gate only), `frontend/src/components/assignments/**`, `frontend/src/lib/{assignments,queries}.ts`, routes in `frontend/src/App.tsx`, matching tests.

**Depends on:** WP01 merged, WP03 Task 1 merged (API frozen). Tests mock `fetch`, so the screens can be built before WP03 Task 7 is done.

**Checks:** `npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend test && npm --prefix frontend run build`; screenshots of each new route in light and dark at 1280 px and 390 px (`.claude/skills/impeccable/scripts/impeccable shot <url>`), paths listed in the PR.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Calm wording in both personas (D28): the Console never uses the Asian Parent voice.
- Ledger categories use the design-system ledger tokens (`--ledger-*`), in this order: on task, screen, off task, break, unverified, paused, offline.
- `unverified` always shows its reason in plain words: `no_check` "No check yet", `camera_moving` "Camera was turning", `camera_dark` "Camera couldn't see", `no_person_seen` "Nobody in view", `model_unknown` "Posture unclear", `sensors_stale` "Camera not reporting", `lock_violation` "A setting change was blocked", `unclear` "Couldn't tell", `budget_exhausted` "Daily AI checks used up", `ai_unavailable` "AI check unavailable", `chair_unavailable` "Chair not reporting".
- Errors from actions are toasts with one action (`notifyError`); 409 shows "Another assignment is already running."; 423 shows "Locked during an assignment."
- When `PARENTSENSE_ENABLED` is off the backend returns 404 for `/api/assignments`: the Console keeps today's self-time Home with no errors.

## Review Focus

- The student closes the tab during an assignment and opens it on another device: the running screen restores from `GET /api/assignments` (state `ACTIVE`) with the right elapsed time, not a fresh start. Pinned in Task 3.

---

### Task 1: Assignment data hooks and shared components

**Files:**
- Create: `frontend/src/lib/assignments.ts`, `frontend/src/components/assignments/{LedgerBar,StateChip,LockBanner,AssignmentCard}.tsx`
- Modify: `frontend/src/lib/queries.ts`
- Test: `frontend/src/lib/assignments.test.ts`, `frontend/src/components/assignments/LedgerBar.test.tsx`

**Interfaces:**
- Consumes: generated `listAssignmentsOptions`, `getLedgerOptions`, `startAssignmentMutation`, `pauseAssignmentMutation`, `resumeAssignmentMutation`, `finishAssignmentMutation`, `markSeenMutation`, `getGuardianViewOptions`, `getPairingOptions`, `setPinMutation`, `adminUnlockMutation`.
- Produces: hooks `useAssignments()` (returns `{ items, active, upcoming, disabled }` where `disabled` is true on 404), `useLedger(id)`, `useAssignmentAction(kind)`; helpers `reasonText(reason)`, `upcomingSorted(items, now)` (by `due_by`), `remainingText(live)`; components `LedgerBar({ totals })` (one segment per non-zero category, accessible label "34 min on task, 5 min unverified, …"), `StateChip({ state })`, `LockBanner()`, `AssignmentCard({ assignment })`.

- [ ] **Step 1: Write the failing tests**: `reasonText("camera_moving") === "Camera was turning"`; `upcomingSorted` orders by `due_by` and drops terminal states; `LedgerBar` with `{on_task: 120, unverified: 60, …0}` renders two segments and the label "2 min on task, 1 min unverified"; `useAssignments` with a 404 response gives `disabled: true` and no toast.
- [ ] **Step 2: Run** `npm --prefix frontend test -- assignments LedgerBar`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests, typecheck and lint. Expected: PASS.
- [ ] **Step 5: Commit** `feat(console): add assignment hooks and ledger components`

### Task 2: Home "Up next" and assignment detail (C-01, C-02)

**Files:**
- Modify: `frontend/src/pages/HomePage.tsx`, `frontend/src/App.tsx` (route `/assignments/:id`)
- Create: `frontend/src/pages/AssignmentPage.tsx` (detail and running views by state)
- Test: `frontend/src/pages/HomePage.test.tsx`, `frontend/src/pages/AssignmentPage.test.tsx`

**Interfaces:**
- Consumes: Task 1.
- Produces: Home lists upcoming assignments as `AssignmentCard`s (title, kind, "Due 20:00", expected minutes) with the empty state kept for none; opening one calls `markSeen`; detail shows the family rules that apply (from `getFamilyRules`) and a **Start** button (48 px touch target).

- [ ] **Step 1: Write the failing tests**: Home with two scheduled items shows both, earliest due first; Home with none shows "No assignments right now. This time is yours."; opening detail POSTs `/api/assignments/a-1/seen` once; Start POSTs `/start` and, on 409, shows the toast "Another assignment is already running."
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, typecheck, lint. Expected: PASS.
- [ ] **Step 5: Commit** `feat(console): show upcoming assignments and the assignment detail`

### Task 3: Running, paused and finished (C-03, C-04, C-13)

**Files:**
- Modify: `frontend/src/pages/AssignmentPage.tsx`, `frontend/src/App.tsx` (when an assignment is `ACTIVE`/`PAUSED`, Home links to it and the shell shows `LockBanner`)
- Test: `frontend/src/pages/AssignmentPage.test.tsx` (extend)

**Interfaces:**
- Consumes: Task 1; `LiveStatus` from `AssignmentView.current`.
- Produces: running view (timer vs goal from `elapsed_seconds`/`remaining_seconds`, `LedgerBar`, current category with reason text, **Pause**, **Take a break** (existing `/api/control` `break`), **Finish** for study blocks, **Hand in** for homework, which links to `/assignments/:id/handin` (built by WP10; until then disabled with "Hand-in arrives in a later update"); paused view per C-04 with **Resume**; finished view per C-13 with the ledger rows and "Finished early, 22 of 30 minutes" when `elapsed < expected`. Elementary wording (C-03 elementary board) when `rules.age_profile === "elementary"`.

- [ ] **Step 1: Write the failing tests**: an `ACTIVE` item with `elapsed_seconds: 600` renders "10:00" and the lock banner; Pause POSTs `/pause` and the view switches on the next poll to "Sharing paused at 17:42. Your guardian sees that you paused."; a `FINISHED` study block with 1320 s of 1800 shows "Finished early, 22 of 30 minutes"; reopening the page with an `ACTIVE` item (fresh render, no local state) shows the running view with the server's elapsed time (Review Focus).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, typecheck, lint. Expected: PASS.
- [ ] **Step 5: Commit** `feat(console): run, pause and finish assignments`

### Task 4: What my guardian sees (C-10)

**Files:**
- Create: `frontend/src/pages/GuardianViewPage.tsx`; route `/guardian-view`; a link from Home and Settings
- Test: `frontend/src/pages/GuardianViewPage.test.tsx`

**Interfaces:**
- Consumes: `getGuardianView`, `getFamilyRules`.
- Produces: the C-10 screen: active family rules in plain words (e.g. `spot_checks: frequent` → "Random checks, about every 45 seconds on average"), the `shares` lines, lock status, the current assignment's ledger; evidence photo list placeholder area that WP10 fills.

- [ ] **Step 1: Write the failing tests**: rules `{spot_checks: "frequent", evidence_photos: {off_task: true, posture: false}}` render "Random checks, about every 45 seconds on average" and "Photos of off-task moments: on" / "Photos of posture warnings: off"; an unpaired desk (`rules: null`) shows "Not paired with a guardian. Nothing is shared."
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** them, typecheck, lint. Expected: PASS.
- [ ] **Step 5: Commit** `feat(console): show what the guardian sees`

### Task 5: First-run PIN and the Admin gate (C-00, C-12)

**Files:**
- Create: `frontend/src/pages/SetupPage.tsx` (route `/setup`)
- Modify: `frontend/src/pages/AdminPage.tsx` (PIN prompt when `pin_set` and no session; the existing note "A desk PIN will protect this page once pairing is built." is removed), `frontend/src/App.tsx` (redirect to `/setup` when `pin_set` is false and ParentSense is enabled)
- Test: `frontend/src/pages/SetupPage.test.tsx`, `frontend/src/pages/AdminPage.test.tsx` (extend)

**Interfaces:**
- Consumes: `getPairing`, `setPin`, `adminUnlock`.
- Produces: C-00 PIN step (6 digits twice, "PINs don't match" inline, explanation "Needed for pairing and maintenance. Keep it from your student."); the pairing-code step shows "Pairing arrives with the cloud update" until WP07 fills `code`; Admin unlock with the PIN; 429 shows "Too many tries. Wait 10 minutes."

- [ ] **Step 1: Write the failing tests**: mismatched PINs show "PINs don't match" and send nothing; matching PINs POST `/api/admin/pin` with `{pin: "482913"}`; Admin with `pin_set: true` shows the PIN prompt and, after a 200 unlock, the engine settings; a 429 shows the wait message as a toast.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full frontend checks and take the screenshots (light and dark, 1280 and 390) for `/home`, `/assignments/<id>` in each state, `/guardian-view`, `/setup`, `/settings/admin`. Fix overflow or contrast problems seen.
- [ ] **Step 5: Commit** `feat(console): add the first-run PIN and gate Admin with it`
