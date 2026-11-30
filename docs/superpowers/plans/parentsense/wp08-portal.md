# WP08 Guardian Portal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A guardian signs in, sets up a household, pairs a desk, sets family rules, creates assignments, watches one live and reads its report: Portal screens P-00 to P-08.

**Architecture:** A new static React app in `portal/`, separate from the Console, hosted on S3 + CloudFront (WP05). It talks only to the Portal API through a client generated from `cloud/openapi/portal.json` with `@hey-api/openapi-ts` (TanStack Query plugin), the same setup as the Console after WP01. Cognito sign-in with `amazon-cognito-identity-js` (SRP); the ID token goes in `Authorization: Bearer`. Live data is polling (`getDeviceStatus` every 5 s on P-04/P-07), not WebSockets.

**Tech Stack:** Vite, React 19, TypeScript strict, TanStack Query 5, React Router, Tailwind 4, `@hey-api/openapi-ts`, `amazon-cognito-identity-js`, vitest + Testing Library + MSW-free `fetch` mocks (same pattern as `frontend/`).

**Spec:** `docs/Asian_Parent_V3_IDEA.md` §3.1, §6.5, §7.1–§7.4, §8.4, §9.4. Flows: `docs/ParentSense_User_Flows.md` Flow 1 (P-00 to P-02), Flow 2 (P-05), Flow 4 (live, P-07), Flow 5 (P-08, Accept/Redo with note), D1–D10, D26 (persona picker). Wireframes: boards `P00-P02-Setup`, `P03-Rules`, `P03-Persona`, `P04-Home`, `P04-Dark`, `P05-NewAssignment`, `P06-Assignments`, `P07-Live`, `P07-Dark`, `P08-Report`, `P08-Dark`, `P-States` (no desk, offline, clock not synced) at https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ; design system https://claude.ai/artifact/BF2hKw8qtqdtHe8Tb64vCW (dark theme required; errors are toasts).

**Owns:** `portal/**`, `.github/workflows/ci.yml` (add a `portal` job only), `cloud/infra/README.md` (deploy-the-Portal section only).

**Depends on:** WP06 Task 1 merged (`cloud/openapi/portal.json`). Tests mock `fetch`, so the screens don't need a deployed API. Deploy (Task 6) needs WP05 applied and WP06 deployed.

**Checks:** `npm --prefix portal ci && npm --prefix portal run check:api && npm --prefix portal run typecheck && npm --prefix portal run lint && npm --prefix portal test && npm --prefix portal run build`; screenshots of each screen, light and dark, 1280 px and 390 px.

## Global Constraints

The index's Global Constraints apply. In this WP also:

- Copy the token CSS (`frontend/src/styles/tokens.css`) into `portal/src/styles/tokens.css` once in Task 1; don't import across apps. A comment at the top says where it came from.
- The Portal never shows raw sensor values from self time (MVP sends none) and never shows a camera image other than hand-ins and evidence photos (WP10).
- Persona voice: Supportive copy by default; Asian Parent Mode copy only on P-03 (picker), P-08 (narrative from the API) and P-09 (Later). Fixed strings come from the wireframe boards.
- Times are shown in the household timezone (`Intl.DateTimeFormat` with `household.timezone`).

## Review Focus

- The ID token expires while P-07 is open: the next poll gets 401, the client refreshes the session once and retries; if refresh fails the guardian lands on sign-in with "Signed out. Sign in again to keep watching." Pinned in Task 2.
- A guardian opens a Portal link to another household's assignment: the API returns 404 and the Portal shows "Not found" with a link home, not an error toast loop. Pinned in Task 5.

---

### Task 1: Scaffold the app and the generated client

**Files:**
- Create: `portal/package.json` (scripts `dev`, `build`, `typecheck`, `lint`, `test`, `gen:api`, `check:api`), `portal/vite.config.ts`, `portal/tsconfig.json`, `portal/eslint.config.js` (same `fetch` ban as the Console), `portal/openapi-ts.config.ts` (input `../cloud/openapi/portal.json`, output `src/client`, plugins `@hey-api/client-fetch`, `@tanstack/react-query`), `portal/src/{main.tsx,App.tsx}`, `portal/src/lib/{config,api}.ts`, `portal/src/styles/tokens.css`, `portal/index.html`, `portal/.env.example` (`VITE_API_URL`, `VITE_COGNITO_USER_POOL_ID`, `VITE_COGNITO_CLIENT_ID`, `VITE_REGION`)
- Modify: `.github/workflows/ci.yml` (job `portal`)
- Test: `portal/src/lib/api.test.ts`

**Interfaces:**
- Produces: `configurePortalClient(getToken: () => Promise<string | null>)` (sets `baseUrl` from `VITE_API_URL` and an interceptor adding `Authorization: Bearer <token>`); `ApiError` handling in one `toToast(error)` helper; `notifyError` toast component copied from the Console pattern.

- [ ] **Step 1: Write the failing test**: after `configurePortalClient(async () => "t0k")`, a generated `getMe()` call sends `Authorization: Bearer t0k` to `${VITE_API_URL}/v1/me`.
- [ ] **Step 2: Run** `npm --prefix portal test`. Expected: FAIL.
- [ ] **Step 3: Implement**; run `gen:api` and commit `src/client`.
- [ ] **Step 4: Run** the full checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(portal): scaffold the Guardian Portal with a generated client`

### Task 2: Sign-in and the session (P-00)

**Files:**
- Create: `portal/src/lib/auth.ts`, `portal/src/pages/SignInPage.tsx`, `portal/src/components/RequireAuth.tsx`
- Test: `portal/src/lib/auth.test.ts`, `portal/src/pages/SignInPage.test.tsx`

**Interfaces:**
- Produces: `interface Auth { signIn(email, password): Promise<void>; signUp(email, password): Promise<void>; confirm(email, code): Promise<void>; signOut(): void; token(): Promise<string | null>; refresh(): Promise<boolean> }`, `createCognitoAuth(config)`, a fake `createMemoryAuth()` for tests; `RequireAuth` redirects to `/sign-in?next=…`. The API client retries a 401 once after `refresh()`.

- [ ] **Step 1: Write the failing tests**: sign-in form submits email and password to `auth.signIn` and navigates to `next`; a 401 followed by a successful refresh retries the request once (two `fetch` calls, second succeeds); a failed refresh redirects to `/sign-in` with "Signed out. Sign in again to keep watching." (Review Focus).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(portal): sign in with Cognito and keep the session fresh`

### Task 3: Household, student and pairing (P-01, P-02)

**Files:**
- Create: `portal/src/pages/{SetupHouseholdPage,PairDeskPage}.tsx`
- Test: matching `*.test.tsx`

**Interfaces:**
- Consumes: `getMe`, `createHousehold`, `createStudent`, `pairDevice`.
- Produces: first sign-in without a household → P-01 (household name, timezone default `Asia/Bangkok`; student name and grade `P1`–`M3`); then P-02 (code input accepting `K7Q2-M9XD` or `k7q2m9xd`, instructions "Open the desk's Console. The code is on the setup screen."); success → "Paired with Ploy's desk" and a link to rules. Errors: 404 "That code didn't match a desk. Check it and try again.", 429 "Too many tries. Wait 10 minutes.", 409 "This desk is paired with another household."

- [ ] **Step 1: Write the failing tests**: P-01 posts `{name: "Wongsakul family", timezone: "Asia/Bangkok"}` then the student `{display_name: "Ploy", grade: "M2"}`; P-02 posts the code as typed and shows the 404, 429 and 409 messages.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(portal): set up a household and pair a desk`

### Task 4: Family rules (P-03)

**Files:**
- Create: `portal/src/pages/RulesPage.tsx`, `portal/src/components/PersonaPicker.tsx`
- Test: `portal/src/pages/RulesPage.test.tsx`

**Interfaces:**
- Consumes: `getSettings`, `updateSettings`.
- Produces: persona picker (Supportive / Asian Parent Mode) with the preset summary from the wireframe; fields `enforcement_buzzer`, `spot_checks` (Off / Normal / Frequent), `ai_images`, `evidence_photos.off_task`, `evidence_photos.posture`, `age_profile`, `cousin_name`; "Custom" chip when `custom`; sync chip "Waiting for the desk" / "Applied on the desk"; the line "Rules change from the next assignment." while one is running.

- [ ] **Step 1: Write the failing tests**: choosing Asian Parent Mode sends `{report_persona: "asian_parent"}` only, and the form then shows the server's preset values; changing `spot_checks` afterwards shows the Custom chip from the response; sync `waiting_for_desk` shows "Waiting for the desk".
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(portal): edit family rules with persona presets`

### Task 5: Home, assignments and the editor (P-04, P-05, P-06)

**Files:**
- Create: `portal/src/pages/{HomePage,AssignmentsPage,AssignmentEditorPage}.tsx`, `portal/src/components/{DeskCard,StateChip,SyncChip}.tsx`
- Test: matching `*.test.tsx`

**Interfaces:**
- Consumes: `getDeviceStatus`, `listAssignments`, `createAssignment`, `updateAssignment`, `cancelAssignment`.
- Produces: P-04 desk card (online / "Offline since 17:42", current assignment and state, current category text), today's assignments, needs-review list (`SUBMITTED`); P-06 list with state and sync chips; P-05 editor (kind, title, subject, work type, start and due times, expected minutes, hand-in methods + default, allow late; no repeat in the MVP) with client checks matching the contracts (homework needs ≥ 1 method; `due_by > start_after`); a 409 on edit shows "The assignment has already started."; 404 on any detail route renders the Not found page (Review Focus).

- [ ] **Step 1: Write the failing tests**: P-04 with `online: false, last_seen: 17:42` shows "Offline since 17:42"; P-05 for homework without methods disables Save with "Choose at least one hand-in method"; Save posts the `Assignment` body with ISO times in UTC computed from the household timezone; P-06 shows "Waiting for the desk" for `sync: waiting_for_desk`; `/assignments/x` with a 404 shows "Not found" and no toast.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks. Expected: PASS.
- [ ] **Step 5: Commit** `feat(portal): show the desk and manage assignments`

### Task 6: Live assignment, report, decision and deploy (P-07, P-08)

**Files:**
- Create: `portal/src/pages/{LivePage,ReportPage}.tsx`, `portal/src/components/{LedgerBar,Timeline,DecisionBar}.tsx`
- Modify: `cloud/infra/README.md` (deploy: `npm --prefix portal run build` with the Terraform outputs as `VITE_*`, `aws s3 sync portal/dist s3://<bucket> --delete`, CloudFront invalidation)
- Test: matching `*.test.tsx`

**Interfaces:**
- Consumes: `getDeviceStatus`, `getReport`, `decideHandin`, `cancelAssignment`. Peek and Nudge buttons are rendered disabled with "Arrives in a later update" until WP11.
- Produces: P-07 timer, `LedgerBar` (same category order and reason texts as the Console WP04), text timeline, paused/offline banners, Cancel with a confirm dialog; P-08 ledger table, timeline, hand-in area (filled by WP10), narrative (filled by WP11), **Accept** and **Redo** (Redo asks for a new due time and an optional note ≤ 140 characters, D10).

- [ ] **Step 1: Write the failing tests**: P-07 polls `getDeviceStatus` every 5 s (fake timers: 3 calls in 10 s); a `PAUSED` status shows "Paused at 17:42"; P-08 renders a ledger row per category with minutes; Redo without a due time can't be sent; Redo with a 141-character note shows "Keep it under 140 characters"; Accept posts `{decision: "ACCEPT"}`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the checks and take the screenshots. Then (human) deploy per the README and run Flow 2 end to end with the Pi from WP07: create an assignment, see it on the Console, start it, watch P-07, finish, open P-08. Record what happened in the PR. That's milestone **M2**.
- [ ] **Step 5: Commit** `feat(portal): watch an assignment live and decide on its report`
