# FocusGuard React frontend

The dashboard uses React 19, strict TypeScript 6, Tailwind CSS 4 and Vite 8. Node.js **24 LTS, version 24.15 or newer**, and npm are required to build or develop it. The verified project runtime is Node 24.22.1; `.node-version` records it. Dependencies use exact versions and `package-lock.json` records the complete resolved graph.

Install the official Node.js 24 LTS distribution for your machine. On Windows, use `npm.cmd` in place of `npm` if PowerShell blocks `npm.ps1`. [Node.js downloads](https://nodejs.org/en/download)

## Production build

Run these commands from `frontend/` on your development machine or Raspberry Pi:

```sh
npm ci
npm run build
```

`npm ci` installs the locked dependencies into `frontend/node_modules`, and `npm run build` writes the dashboard to `frontend/dist`. From another directory, point `--prefix` at the frontend directory, for example `npm --prefix /path/to/focusguard/frontend run build`.

From `frontend/`, start the Python API in its own `uv` environment:

```sh
uv run --project ../backend --locked uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000> to use the production build. FastAPI serves the generated `dist/` directory. If the build is absent, `/` shows build instructions and the API remains available. Hash-based routes support dashboard navigation. [Raspberry Pi deployment](../docs/HARDWARE.md)

## Development

Run the Python API above in one terminal, then run these commands from `frontend/` in another:

```sh
npm ci
npm run dev
```

Open <http://127.0.0.1:5173> for hot reload. The dev and preview servers bind to loopback and proxy `/api`, `/docs`, and `/openapi.json` to `http://127.0.0.1:8000` by default. The proxy preserves Host and Origin for HTTP writes and WebSocket connections.

If your backend runs on a different origin, copy `.env.example` to `.env` in `frontend/` and set `FOCUSGUARD_API_ORIGIN`, then restart Vite. Shell environment variables take precedence over `.env`. `npm run preview` serves the built dashboard with the same proxy at <http://127.0.0.1:4173>. [Vite environment configuration](https://vite.dev/config/#using-environment-variables-in-config)

## Quality checks

```sh
npm run typecheck
npm run lint
npm test
npm run build
```

Vitest and React Testing Library verify behavior in jsdom. Browser layout and hardware behavior require their own verification; DOM tests do not establish those results.

## Code organization

`src/lib/` holds the typed API contract, HTTP client, live-data hooks and formatting helpers. `src/components/` holds shared UI components, and `src/pages/` holds feature screens. TanStack Query manages server state, React Router handles navigation, Recharts renders data trends, and React Hook Form with Zod validates settings. Tailwind theme tokens and shared styles are in `src/index.css`.

**Admin → Camera setup** (and, in development builds, the PC camera lab under **Admin → Developer**) controls the Python backend camera. `src/lib/vision/usePcCamera.ts` polls `/api/vision/status` and sends input, start, stop, calibration, view and preview controls. `posture.ts` and `protocol.ts` contain display/API types, label text and tracking guidance. Pose inference, calibration and all posture logic live in `backend/vision/`.

Default capture uses the camera attached to the backend machine, including when the dashboard is opened remotely. Demo-only **PC camera mode** requests browser webcam permission and sends JPEG frames to that Python pipeline over `/api/vision/pc-camera` WebSocket, using `['focusguard-pc', browserToken]` subprotocols. No token appears in status or URLs. The browser performs no pose inference. Capture is at most 640×480/10 FPS with one frame waiting for a JSON acknowledgement. Its video preview stays in the browser; frames sent to Python stay in memory and are not recorded or sent to cloud AI.

Disabling PC mode, permission failure, navigation/hiding or disconnection releases tracks and restores the previous native camera profile and calibration. It resumes only if previously running/loading. Explicit workspace/simulation/global-stop actions cancel capture without reopening the previous camera. The default status response has derived metadata and no body landmark arrays. **Enable local debug preview** explicitly enables a server-rendered MJPEG stream with the skeleton; it is off by default. A native capture started from this panel stops on navigation/hiding, while a pre-existing headless pipeline remains running.

Use the backend project's `uv` vision extra and download its verified local model before enabling the Python camera. [Python camera setup](../docs/PC_CAMERA.md)

Keep API credentials and cloud configuration in `backend/.env`. Vite exposes `VITE_*` variables to the browser.
