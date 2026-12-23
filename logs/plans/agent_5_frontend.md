# Agent 5: Frontend TypeScript & SSE Streaming Fixes

## Goal
Fix all 6 TypeScript compilation errors, fix SSE streaming buffer/CRLF/flush bugs, and enforce `tsc --noEmit` in the frontend build pipeline.

## Owned Files
- `frontend/src/app/components/DiagramViewer.tsx`
- `frontend/src/app/components/scratchpad/ScratchpadExcalidraw.tsx`
- `frontend/src/app/pages/Whiteboards.tsx`
- `frontend/src/app/pages/onboarding/OnboardingProviderPage.tsx`
- `frontend/src/app/lib/api/ask.ts`
- `frontend/src/app/lib/api/study.ts`
- `frontend/package.json`

---

## Errors & Exact Fixes

### 1. `DiagramViewer.tsx:208` TS2322 (`style` prop on `TransformWrapper`)
- **Where**: `frontend/src/app/components/DiagramViewer.tsx:208`
- **Root cause**: `TransformWrapper` from `react-zoom-pan-pinch` does not accept `style` prop.
- **Fix**: Move `style={{ width: "100%", height: "100%" }}` to a wrapping `<div className="w-full h-full">` around `<TransformWrapper>` (or use `TransformComponent`'s `wrapperStyle` prop).

### 2. `ScratchpadExcalidraw.tsx:29` TS7006 (`api` implicitly `any`)
- **Where**: `frontend/src/app/components/scratchpad/ScratchpadExcalidraw.tsx:29`
- **Root cause**: `excalidrawAPI={(api) => { apiRef.current = api; }}` has untyped parameter `api` under strict TypeScript.
- **Fix**: Import `ExcalidrawImperativeAPI` from `@excalidraw/excalidraw/types` (or `@excalidraw/excalidraw/types/types` — check installed `@excalidraw/excalidraw` type exports) and type `apiRef = useRef<ExcalidrawImperativeAPI | null>(null)` and `excalidrawAPI={(api: ExcalidrawImperativeAPI) => ...}`.

### 3. `Whiteboards.tsx:141` TS2322 (`string | null | undefined` -> `string | undefined`)
- **Where**: `frontend/src/app/pages/Whiteboards.tsx:141`
- **Root cause**: `wb.deletedAt` can be `null`, while `WhiteboardCardProps.deletedAt` (`WhiteboardCard.tsx:14`) is `deletedAt?: string`.
- **Fix**: Pass `deletedAt={wb.deletedAt ?? undefined}`.

### 4. `OnboardingProviderPage.tsx:362,378,400` TS2367 (3 errors on `"openai_compat"`)
- **Where**: `frontend/src/app/pages/onboarding/OnboardingProviderPage.tsx:41-44,362,378,400`
- **Root cause**: `CLOUD_PROVIDERS` at `:41-44` is `as const` containing only `"gemini"` and `"groq"`, so `id === "openai_compat"` has no type overlap.
- **Fix**: Check whether `"openai_compat"` was intentionally removed from `CLOUD_PROVIDERS` or forgotten. If removed, delete the dead `openai_compat` branches at `:362`, `:378`, `:400` (or type `id: string` if `openai_compat` is to be added to `CLOUD_PROVIDERS`).

### 5. SSE streaming drops trailing events & fails on `\r\n\r\n`
- **Where**: `frontend/src/app/lib/api/ask.ts:105-124`, `frontend/src/app/lib/api/study.ts:165-183`
- **Root cause**: Both SSE loops duplicate parsing logic, split only on `"\n\n"`, and break immediately on `done` without calling `decoder.decode()` or processing the remaining `buffer`.
- **Fix**:
  1. Extract a shared `consumeSSEStream(body: ReadableStream<Uint8Array>, onEvent: (evt: any) => void)` helper (e.g., in `frontend/src/app/lib/api/client.ts` or `sse.ts`).
  2. Normalize `\r\n` -> `\n` (or split on `/\r?\n\r?\n/`), flush `decoder.decode()` when `done` is true, and process any final non-empty `buffer` frame after the read loop.
  3. Call this helper from both `ask.ts` and `study.ts`.

### 6. Enforce `tsc --noEmit` in `frontend/package.json`
- **Where**: `frontend/package.json` (`scripts.build`)
- **Fix**: Update `"build"` to `"tsc --noEmit && vite build"` (or add `"typecheck": "tsc --noEmit"` and run both) so TypeScript errors cannot slip past builds.

---

## Verification
```bash
cd frontend && npx tsc --noEmit && npm run lint && npm run build
```
