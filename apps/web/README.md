# Conversor Generator — Web

React 19 + TypeScript + Vite 7 frontend for Conversor Generator. It uploads PDFs,
images and spreadsheets, tracks progress live over SSE, previews generated
workbooks and exposes the conversion audit trail down to cell provenance.

The frontend never parses PDFs. It talks only to the API: `/api/v1` by default, or the
`VITE_API_BASE` value baked in at build time.
There is no account system: each browser keeps its own local session (device id +
cookie) and only sees its own files.

> **Local only.** The dev server listens on `localhost:5173` (Vite default). It
> proxies `/api` to a local API. Everything the app stores lives in this browser
> (localStorage, a cookie and IndexedDB), not on a server account. See
> [`docs/STORAGE.md`](../../docs/STORAGE.md) for the full map.

## Requirements

- Node.js 22 (recommended; same major as the Docker images). Vite 7 requires Node.js 20.19+ or 22+; `starter-local-server.cmd` checks for this.
- The contracts package at `packages/contracts` (installed via `file:../../packages/contracts`)
- A running API: `apps/api` on port 3000 (full mode), or the engine on port 8000 (standalone mode)

## Install

This app is **standalone** (not part of an npm workspace):

```bash
npm --prefix packages/contracts ci
npm --prefix packages/contracts run build
npm --prefix apps/web ci
```

Run these commands from the repository root. The contracts package must be
built before installing/building the frontend because the frontend imports its
compiled ESM entrypoint.

## Pages and routes

Routes are defined in `src/App.tsx`. Heavy pages are loaded lazily.

| Route | Page | What it does |
| --- | --- | --- |
| `/` | Home (`home-page.tsx`) | Select PDFs, images or spreadsheets, set conversion options and start a batch upload. |
| `/batches/:id` | Batch (`batch-page.tsx`) | Live progress of every item in a batch. Retry, cancel or seal from here. |
| `/batches` | Batches (`batches-page.tsx`) | Browse the current browser's batches. |
| `/conversions/:id` | Conversion (`conversion-page.tsx`) | Pipeline progress for one conversion, streamed over SSE. |
| `/conversions/:id/result` | Result (`result-page.tsx`) | Summary, sheet selector, workbook preview and downloads for workbook, text, CSV/XLSX fields and batch exports when available. |
| `/conversions/:id/audit` | Audit (`audit-page.tsx`) | The 12 audit tabs, from overview and timeline to pages, cells and issues. |
| `/history` | History (`history-page.tsx`) | Conversions of this browser's device, with search, status filter and delete. |
| `/sources` and `/sources/:id` | Sources | Manage authorized folders and review imported files. |
| `/schedules`, `/automations`, `/automations/:id` | Automations | Create, inspect and manage scheduled folder processing when the backend advertises the feature. |
| `/assistant` | Assistant (`assistant-page.tsx`) | Chat over converted documents and conversation attachments through the engine. |
| `/settings` | Settings (`settings-page.tsx`) | Reads `/settings` (feature flags, limits, retention) and shows the engine version. |
| `/settings/local-models` | Local models (`local-models-page.tsx`) | Inspect and manage supported local model configuration. |
| `*` | Not found | Fallback. |

## Upload behavior

Uploads use the resumable batch API, not the legacy single-shot `POST /conversions`:

1. `POST /batches` creates a batch for the session.
2. `POST /batches/:id/items` registers each file and returns an upload session.
3. Parts are sent with `PUT /uploads/:id/parts/:n` and the `x-part-sha256` header. Each part is hashed with SHA-256 in the browser before it is sent.
4. `POST /uploads/:id/complete` assembles the file and checks the whole-file hash.
5. `POST /batches/:id/seal` closes the batch once every item is uploaded.

Up to **3 documents transfer at the same time** (`MAX_PARALLEL_TRANSFERS` in
`src/services/transfer.ts`). This is client-side politeness. Within one document, parts are sent one at a time. `UPLOAD_CONCURRENCY` is not used by the web client and is not advertised by the server.

Before upload, the client validates size against `upload.max_file_bytes` from `/settings`. Both backends return `null` by default, so the client does not check size. Batch items and resumable uploads have no size ceiling by default. The only single-request cap in the standalone engine is on the legacy `POST /conversions` (`min(CONVERTER_MAX_PDF_BYTES, UPLOAD_MAX_BYTES)`, 50 MiB by default), which the web client does not use. `LARGE_FILE_HASH_WARNING_BYTES` (`src/services/transfer.ts`) is defined but not read.

Interrupted uploads resume from the server's `next_part`, so parts already
confirmed are not sent again.

### Persistence across reloads

- **IndexedDB `pdf2x-uploads`** (`src/lib/upload-persistence.ts`) stores **metadata only**: names, sizes, options, state and upload/conversion ids. It never stores `File` or `Blob` bytes.
- After a reload, queued items that still need bytes show as `needs_reselection`. Select the same files again to continue; the upload resumes from the server's `next_part`.

## Browser storage

| Key | Where | Purpose |
| --- | --- | --- |
| `pdf2x.device_id` | localStorage | Anonymous device identity sent as `x-device-id`. |
| `pdf2x_device` | cookie (readable by scripts, `SameSite=Lax`, 1 year) | Same device id. Written by the web app so clearing one of the two stores does not create a new workspace. |
| `pdf2x.auth` | localStorage (Zustand persist) | Bearer token and user from `/auth/anonymous` (`src/stores/auth.ts`). |
| `pdf2x-uploads` | IndexedDB | Upload queue metadata (see above). |

The API also sets its own HttpOnly cookie, `pdf2x_device_id`, for headerless
requests. The web app cannot read it.

If a persisted bearer token is expired or the API's signing key changed, the
first request returns `401 UNAUTHENTICATED`. The web client renews the anonymous
session once and retries only that rejected request; concurrent failures share
the same renewal. `403` and network errors do not trigger renewal. Keep the
engine's `JWT_SECRET` stable across restarts so existing browser sessions remain
valid; a deliberate key rotation requires browsers to renew their sessions.

Clearing site data gives the browser a new device identity, so its history is
not visible from the old one. Conversions stay on the local server.

## Development

`npm run dev` starts Vite in `standalone` mode and proxies `/api` to
`http://localhost:8000` by default. To use the full NestJS gateway, select the
`full` mode, which proxies to port 3000:

```bash
npm run dev:full
```

Use `npm run dev:standalone` for an explicit standalone start. Override either
target with `VITE_API_PROXY_TARGET` in the environment or the mode-specific
`.env` file. The root scripts also provide `npm run dev:web` and
`npm run dev:api`.

SSE streams are proxied with buffering disabled, so progress updates arrive live.

## Build

```bash
npm ci              # reproduce the locked frontend dependencies
npm run build       # tsc --noEmit && vite build -> dist/
npm run preview     # serve dist/ locally
```

`dist/` is the build output. In **standalone mode** the engine serves it from
`apps/web/dist` at `/`, so after `npm run build` the whole product runs from
`http://127.0.0.1:8000`. `starter-local-server.cmd` builds it automatically when it is missing (compiling
`packages/contracts` first and installing dependencies with `npm ci` when
`node_modules` is absent). `--rebuild-web` forces a new build.

## Test

```bash
npm test          # vitest run (jsdom + @testing-library/react)
npm run test:watch
npm run e2e        # Playwright end-to-end tests (requires its configured backend)
```

Coverage of the critical logic: progress weights, API error/header handling, SSE
frame parsing and resume, upload validation, and the audit tabs.

## Environment

| Variable | Default | Description |
| --- | --- | --- |
| `VITE_API_BASE` | `/api/v1` | API base URL baked into the bundle **at build time**. Precedence: a non-empty `VITE_API_BASE` wins; otherwise `/api/v1` is used. Keep the default when the dev proxy (dev) or nginx (Docker) forwards `/api`. Use an absolute URL (for example `http://localhost:8000`) only when the API runs on another local origin. |
| `VITE_API_PROXY_TARGET` | `http://localhost:8000` | **Dev-only** proxy target for `npm run dev` (`standalone` mode). `npm run dev:full` targets `http://localhost:3000`. Read from the environment or the mode-specific `.env` file by `vite.config.ts`. |

## Docker

The Docker build context must be the **repository root**, because the app links
`packages/contracts`:

```bash
docker build -f apps/web/Dockerfile -t pdf2x-web .
docker run --rm -p 8080:80 -e API_UPSTREAM=http://host.docker.internal:3000 pdf2x-web
```

The image is a multi-stage build (`node:22-alpine` → `nginx:alpine`), installs the
frontend dependencies with `npm ci` from the lockfile, serves the SPA
with history fallback and proxies `/api` to `API_UPSTREAM` (default `http://api:3000`)
with SSE buffering disabled. To change `VITE_API_BASE` in this image, pass the build
argument: `docker build --build-arg VITE_API_BASE=... -f apps/web/Dockerfile .`

For the full stack in containers on your machine (interface, API and engine), see
[`docs/DEPLOY.md`](../../docs/DEPLOY.md).

## Related docs

- [`docs/FLOW.md`](../../docs/FLOW.md) — end-to-end flow
- [`docs/CONFIGURATION.md`](../../docs/CONFIGURATION.md) — environment reference
- [`docs/OPERATIONS.md`](../../docs/OPERATIONS.md) — backup, cleanup and logs
