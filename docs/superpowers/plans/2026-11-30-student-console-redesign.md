# Student Console redesign (local frontend) — implementation plan

**Date:** 30 Nov 2026
**Goal:** turn `frontend/` (the FocusGuard dashboard) into the **ParentSense Student Console** described in `docs/ParentSense_User_Flows.md` (Flows 1–10, calls D1–D24) and drawn in the wireframes. Remove the simulation-first and marketing UI. Use only backend routes that exist today; build nothing that fakes a feature the backend doesn't have.

**Sources of truth, in order:** `docs/Asian_Parent_V3_IDEA.md` (spec) → `docs/ParentSense_User_Flows.md` (flows, D-calls) → the design system and wireframes (below) → `PRODUCT.md`.

- Design system (tokens, component specs): https://claude.ai/artifact/BF2hKw8qtqdtHe8Tb64vCW. Local copy of its source: the scratchpad `ds/project/` folder (`tokens.css`, `components/bundle.css`, `components/bundle.js`, `README.md`). Port values from there; don't re-invent them.
- Wireframes: https://claude.ai/artifact/NLqnvsfY94T9cjbWs3UmuZ. Local copies: scratchpad `wf/project/*.dc.html` (C-01, C-11/C-12, C-14 to C-18 matter here).

## Scope

**In:** self time (Flow 7), chair and sensors (Flow 8, Console side), comfort settings, admin settings, camera setup, dark theme, toasts for errors, reminder cards, release vs development builds (D23).

**Out (the backend has no routes yet, §9.5):** assignments, hand-in, guardian view, family rules, pairing, PIN, self-sharing, proposals. The UI shows honest placeholders for these where the wireframes put them (below). It must not call `/api/assignments` or any other route that doesn't exist.

## Backend routes the Console may use

`GET /api/state` (1 s polling, as today), `/api/live` (optional), `GET /api/history`, `GET /api/sessions`, `GET /api/sessions/{id}`, `POST /api/sessions/{id}/summary`, `GET /api/events`, `GET/PATCH /api/settings`, `POST /api/control`, `GET /api/export`, `GET /api/metrics`, `/api/vision/*`, `POST /api/mode`, `POST /api/demo`, `POST /api/demo/vision-source`, `/api/vision/pc-camera` (WebSocket). See `backend/API.md`.

## Information architecture

Top navigation (a bar on wide screens; a bottom tab bar under 640 px). Five entries:

| Route | Screen | Wireframe |
|---|---|---|
| `/home` (default) | **Home**: "Hi. This time is yours." Self-time status, an "Up next" area with the empty state "No assignments right now. This time is yours." plus one line: "Assignments appear here once your desk is paired with a guardian." Shortcuts to My desk and History. | C-01 |
| `/desk` | **My desk**: session bar (state, elapsed, next break, Start / Take a break / Back to desk / Pause / Resume / End session), Posture card (PostureChip + share this session + calibrated / Recalibrate link), Smart Chair card (sitting time, still / moving from movement data, longest sitting, battery), Room tiles (temperature, humidity, noise, light estimate), Study conditions score with its four parts. Reminder card overlay. | C-14, C-14 states |
| `/history` | **My history**: range control (Last hour / Today / 7 days), Time at the desk chart, posture and temperature charts, session journal, Export CSV. `/history/:id` = **Session summary** (C-15). | C-16, C-15 |
| `/sensors` | **Desk & sensors**: one DeviceRow per part (Smart Chair, DHT11, microphone, camera + posture model, pan servo, buzzer, cloud/MQTT + storage, Pi/service). Chair failure shows the adapter status, `error` and `hint`. | C-17 |
| `/settings` | **Settings**: Comfort (reminder thresholds, break intervals, sound, adaptive reminders), "Share during self time" shown disabled with "Available once your desk is paired", then a link to **Admin**. `/settings/admin` = **Admin**: engine/device settings (`occupancy_pause_seconds`, `occupancy_end_minutes`, `sensor_stale_seconds`, `confidence_min`, `auto_session`, score weights), **Camera setup** (start/stop camera, front/side view, calibrate posture, optional local preview), and in development builds only a **Developer** section (D23). No PIN gate yet: Admin shows a plain note "A desk PIN will protect this page once pairing is built." | C-11, C-12, C-18 |

Old routes (`/overview`, `/sessions`, `/analytics`, `/devices`) redirect to the new ones.

## Rules (from the flows and the design system)

1. **No eyebrows/kickers above headings, no marketing taglines** ("A good space for good work", "Thoughtful technology…", "A LITTLE MORE BALANCE", "v2.0", avatar "Y", "Your workspace", breadcrumb "Workspace >"). Page headings are plain: "My desk", "My history", "Desk & sensors", "Settings".
2. **Missing data is never 0.** Every value that can be `null` renders "No reading" (or the specific reason). Noise is labelled "dBFS · relative". Light is "≈ N lx · estimate" and hidden when `vision_runtime.cameraMoving` or null. Posture: six labels with plain words (GOOD "Good posture", SLOUCH "Slouching", LEAN_FORWARD "Leaning forward", LEAN_LEFT_RIGHT "Leaning to the side", NO_PERSON "Nobody in view", UNKNOWN "Not sure right now"); UNKNOWN never looks like a warning.
3. **Errors are toasts** (D15): one sentence + at most one action, bottom centre above the bottom tab bar; auto-hide 6 s unless it has an action; one at a time. Lasting conditions (backend unreachable, chair not reporting) are inline notices on the screen they affect. Success confirmations are not toasts: the UI changing is the confirmation (e.g. the session bar flips to "On a break"). Keep at most a short status toast for actions whose result isn't visible (Settings saved).
4. **Reminders are ReminderCards** (D17), not toasts: derived from new warning events in `state.events` (`POSTURE_WARNING`, `LEAN_WARNING`, `NOISE_WARNING`, `WARM_WARNING`, `HUMIDITY_WARNING`, `BREAK_REMINDER`, `EYE_BREAK_REMINDER`). Show the newest event not yet dismissed, one at a time, "Got it" dismisses (remember dismissed ids in memory). `BREAK_REMINDER` offers "Take a break" (calls control `break`) + "Not now". Only events newer than page load.
5. **Simulation is development-only** (D23). `import.meta.env.DEV` gates: the demo scenario lab (DemoLab), the PC camera lab (PcCameraPanel), the demo/hardware mode switch, the vision-source switch, the Accepted/Rejected telemetry diagnostics, evaluation metrics. They live in Admin → Developer and nowhere else. In any build, if `state.mode === 'demo'` the shell shows one quiet persistent label "Simulated data" (honesty: simulated values stay labelled) — no promotional banner.
6. **Dark theme:** `data-theme` on `<html>`: follows `prefers-color-scheme` by default, with a Theme control (System / Light / Dark) in Settings, persisted to `localStorage`. All colours come from tokens; no raw Tailwind palette colours (`stone-*`, `emerald-*`, `rose-*`, `amber-*`, hex literals) in components.
7. **Tokens:** port `tokens.css` (light + dark) into `src/index.css` and expose them to Tailwind via `@theme` (e.g. `--color-surface: var(--surface)`), so utilities like `bg-surface text-ink border-line` switch with the theme. Keep the existing names that FocusGuard already used (canvas, ink, muted, pine, pine-dark, sage, sage-light, lime, line) and add surface, muted-strong, on-pine, on-lime, warning-*, danger-*, neutral-*, info-*, ledger-*. Body text that is secondary uses `muted-strong` (contrast), not `muted`.
8. **Fonts must work offline** (the Console runs on the home LAN, maybe without internet): self-host Inter, Bricolage Grotesque (display: page titles, big numbers), IBM Plex Mono (times, enums, numeric detail) and IBM Plex Sans Thai (fallback for Thai text) as woff2 under `frontend/public/fonts/` (or `src/assets/fonts/`) with `@font-face`; no Google Fonts URL. Fetch with `.claude/skills/impeccable/scripts/impeccable font-fetch <Family>` (from the repo root) or download the woff2 files from the fonts' official repositories; subset to Latin (+ Thai for Plex Sans Thai) if the tool offers it. Keep total font weight reasonable (≤ ~400 KB).
9. **Components** (in `src/components/ui.tsx` or a `src/components/console/` folder): port Card, Button (primary/secondary/ghost/danger, `touch` 48 px), Badge, StatCard, EmptyState, ErrorNotice (inline, lasting conditions only), Toast, PostureChip, ReadingTile, DeviceRow, ReminderCard from the design system's `bundle.js`/`bundle.css` behaviour and look. Icons: `lucide-react` only (no Unicode glyphs or emoji as icons).
10. **Accessibility:** touch targets ≥ 44 px (Console actions 48 px), visible focus ring in `pine`, `aria-live` for the reminder card (polite) and error toasts (assertive), `prefers-reduced-motion` respected, text selection/scrollbar/caret themed from the palette, `tabular-nums` on every number, labels on every input.
11. **Copy:** plain, second person to the student, sentence case, verbs on buttons. Examples are in the wireframes. No claims about accuracy; nothing measured is implied.
12. **Charts:** reuse/refactor `components/charts/HistoryChart.tsx` (recharts). One series per chart, single hue (`pine`), 2 px line, gaps where data is missing (never drawn as 0), recessive grid, tooltip on hover. No dual axes.

## What to delete or move

- `App.tsx` sidebar (logo block, "My study space", "WORKSPACE"/"PREFERENCES" labels, privacy promo card, avatar footer), header breadcrumb/avatar/bell, page eyebrow/title/description table, footer taglines, demo banner, privacy modal (its honest content moves to a short "Privacy on this desk" section in Settings: camera frames and audio stay on the desk; only derived values are stored).
- `DeskIllustration`, `ObservationTimeline`, `GyroscopeCard`, `ConditionScore`, `EventsList`: replace with the new My desk composition; keep logic you can reuse (e.g. `studyConditions.ts`, `format.ts`). A short "Recent reminders" list on My desk may reuse EventsList logic.
- `AnalyticsPage` "Live diagnostics", "Accepted/Rejected telemetry" → Developer section (DEV only). "Reminders by local hour" may stay in History.
- `SettingsPage`: split into Comfort (Settings) and Engine/device + Camera (Admin). The `cloud_ai_consent` toggle is superseded by the guardian's `ai_images` rule (spec §8.2); remove it from the UI (keep the field in the PATCH payload untouched).

## Verification (required before reporting done)

From the repo root:

```sh
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```

All must pass. Update or rewrite tests in `src/**/*.test.tsx` to match the new screens (keep coverage of: missing data renders "No reading", chair unreachable shows hint + error, settings validation, session controls call `/api/control`, DEV-only gating hides demo tools in production mode — test via a mocked `import.meta.env.DEV`). Delete tests for deleted components.

Then render it: start the backend in simulator mode (`uv run --project backend --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000` from the repo root, after `npm --prefix frontend run build`) and capture each route in light and dark at 1280 px and 390 px with `.claude/skills/impeccable/scripts/impeccable shot <url>` (run from the repo root; see its `--help`). Fix overflow, collisions and contrast problems seen in the shots. Report the screenshot paths.

## Constraints

- Don't touch `backend/`, `chair/`, or anything outside `frontend/` except the font files and this plan's checklist.
- Don't commit or push. Leave the work in the working tree on branch `feat/student-console`.
- Keep TypeScript strict and lint clean; no `any`.
- Don't add dependencies unless needed; no UI kit.
