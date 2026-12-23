# Agent 4: Backend API Fixes

## Goal
Fix `/api/*` 404s shadowed by SPA fallback, lifespan task lifecycle, unhandled exception leakage, `stream_ask` error persistence, and settings/CORS gaps.

## Owned Files
- `scholarai/api/app.py`
- `scholarai/api/routers/ask.py`
- `scholarai/api/routers/settings.py`

---

## Errors & Exact Fixes

### 1. SPA catch-all returns `200 OK` HTML for missing `/api/*` routes
- **Where**: `scholarai/api/app.py:213-215`
- **Root cause**: `app.frontend("/", directory=str(frontend_dist))` registers a catch-all SPA fallback. Any unmatched `/api/*` request (e.g. `GET /api/nonexistent`, `GET /api/models`) returns `200 OK` `index.html`, breaking `tests/api/test_app.py::test_404_handler` and causing frontend `res.json()` to throw `SyntaxError`.
- **Fix**: Before `app.frontend(...)`, register an explicit catch-all for `/api/{path:path}` (all methods):
  ```python
  @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"], include_in_schema=False)
  async def api_not_found(path: str):
      raise HTTPException(status_code=404, detail=f"Not found: /api/{path}")
  ```
  Verify `tests/api/test_app.py::test_404_handler` returns `404` JSON while `/` and `/library` still serve `index.html`.

### 2. Lifespan background tasks dropped & never cancelled on shutdown
- **Where**: `scholarai/api/app.py:51-53`
- **Root cause**: `asyncio.create_task(warmup_embedding_cache())` and `asyncio.create_task(start_backup_scheduler())` drop task references (risking GC mid-flight) and are not cancelled/awaited on shutdown.
- **Fix**: Store tasks in a `bg_tasks = [asyncio.create_task(...), ...]` list inside `lifespan`; on shutdown (after `yield`), cancel and `await asyncio.gather(*bg_tasks, return_exceptions=True)`.

### 3. Internal exception leaked in 500 handler & duplicate `_load()` in `/api/health`
- **Where**: `scholarai/api/app.py:159-165,174-205`
- **Root cause**:
  - `unhandled_error_handler` returns `{"detail": str(exc)}`, leaking internal paths/DB errors.
  - `/api/health` imports and calls `load_settings()` twice (`:174-176` and `:195-197`) and swallows Ollama errors with bare `except Exception: pass` (`:191-192`).
- **Fix**:
  1. Log full traceback via `logger.exception(...)` in `unhandled_error_handler` and return generic `{"detail": "Internal server error"}`.
  2. Deduplicate `load_settings()` in `health()` and log Ollama check exceptions at `logger.debug`.

### 4. `stream_ask` persists partial assistant message on stream error
- **Where**: `scholarai/api/routers/ask.py:78-81`
- **Root cause**: `finally:` saves `parts` to `chat_service` even if `stream_ask` emitted an `error` event or raised an exception mid-stream.
- **Fix**: Track `had_error = False` (set `True` when `evt["type"] == "error"` or exception occurs); only persist the assistant message if `not had_error and parts`.

### 5. Settings fallback hardcoded & CORS missing `127.0.0.1:3000`
- **Where**: `scholarai/api/routers/settings.py:92-93`, `scholarai/api/app.py:68-84`
- **Fix**:
  1. Read default model fallback in `settings.py:92-93` from `get_settings().models.routing` instead of hardcoded `"qwen3:8b"`.
  2. Add `"http://127.0.0.1:3000"` to `allow_origins` in `app.py`.

---

## Verification
```bash
uv run pytest tests/api/test_app.py tests/test_lifespan.py -v
```
And live check:
```bash
curl -i http://127.0.0.1:8000/api/nonexistent-route-404-check  # expect HTTP/1.1 404
```
