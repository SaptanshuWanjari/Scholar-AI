# End-to-end tests

These Playwright tests exercise the ScholarAI frontend and FastAPI backend integration.

## Prerequisites

Both backend and frontend dev servers must be running:

```bash
# Terminal 1 — backend
uv run scholar serve

# Terminal 2 — frontend
cd frontend
npm run dev
```

## Install browsers

Run once after installing `@playwright/test`:

```bash
cd frontend
npx playwright install chromium
```

## Test suites

- `e2e/tests/navigation-and-health.spec.ts` — `/api/health`, workspace route rendering, 404 handling, zero page/5xx errors
- `e2e/tests/courses-and-jobs.spec.ts` — Course CRUD via UI + `/api/jobs`, `/api/jobs/dlq`, and `Idempotency-Key` reindex checks
- `e2e/tests/documents-ingestion.spec.ts` — Markdown upload via `/documents` (exercises Rust chunking + overlap detection) and cleanup
- `e2e/tests/ask-and-search.spec.ts` — `/search` API integration and deterministic `/ask` UI source/answer rendering
- `e2e/tests/pyq-and-settings.spec.ts` — `/settings` and `/exam-analysis` API/UI integration
- `e2e/tests/chat.spec.ts` — Live Ollama `/ask` smoke test
- `e2e/tests/upload.spec.ts` — Live PDF upload smoke test

## Run tests

```bash
cd frontend
npm run test:e2e
```

Run with the Playwright UI for debugging:

```bash
npm run test:e2e:ui
```
