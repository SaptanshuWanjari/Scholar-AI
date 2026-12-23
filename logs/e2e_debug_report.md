# ScholarAI E2E Debug Log

Date: 2026-12-23
Scope: RAG pipeline, Backend API, DB calls (SQLite + LanceDB), Frontend integration, Test suite.
Status: Read-only investigation (no source files modified).

---

## 1. Live E2E Probe Results

### Environment & Models
- `config/default.toml:10` sets `embedding = "qwen3-embedding:0.8b"` and `vision = "qwen2.5vl:3b"`.
- Installed Ollama models (`ollama list`): `qwen3-embedding:0.6b`, `qwen3-embedding:8b`, `qwen3:8b`, `gemma4:12b`, `gemma4:31b-cloud`, `llama3.2:latest`.
- Live `GET /api/health` returned `{"status":"ok","ollama_reachable":true,"embed_available":false,"embed_model":"qwen3-embedding:0.8b"}`.
- Live `POST /api/documents/upload` + `GET /api/jobs/{id}` failed: `model "qwen3-embedding:0.8b" not found, try pulling it first (status code: 404)`.
- Live `POST /api/ask` failed with HTTP 500 for the same missing model.
- Isolated E2E run (`qwen3-embedding:0.6b` + `build_graph().compile()`): `ingest_file` returned `indexed`, RAG returned `route=quick_qa`, `grounded=True`, `sources=1`, answer `"The average time complexity of QuickSort is **O(n log n)** [Source: QuickSort, p.1]."`.

### Test & Build Suites
- `uv run pytest --tb=short -q`: aborted at collection (`tests/test_pymupdf.py:3`, `FileNotFoundError` on missing local PDF).
- `uv run pytest --ignore=tests/test_pymupdf.py --tb=short -q`: `14 failed, 114 passed, 22 skipped, 58 warnings, 1 error`.
- `cd frontend && npx tsc --noEmit`: failed with `6` TypeScript errors across `4` files.
- `cd frontend && npm run build`: exited `0` (Vite skips `tsc`, masking type errors).
- Browser CDP (`chrome_devtools` MCP): blocked (`DevToolsActivePort` missing; Chrome remote debugging not active).

---

## 2. Bugs

### DB & Storage (`scholarai/storage/`, `scholarai/ingest/`, `scholarai/api/`)
1. **LanceDB `list_tables()` membership check always False** (`scholarai/storage/vectors.py:334,391`): LanceDB `0.33.0` `db.list_tables()` returns `ListTablesResponse(tables=[...], page_token=None)`, not `list[str]`. `NOTEB_TABLE_NAME in db.list_tables()` is always `False`. `_noteb_table()` always returns `None` (breaking `search_notebook_chunks` and `delete_notebook_chunks`), and `add_notebook_chunks` always calls `create_table()`, failing with `TableAlreadyExistsError` after the first notebook.
2. **`hybrid_search` return type mismatch** (`scholarai/storage/vectors.py:265-266`): returns `[]` instead of `([], 0)` when `not _has_table()` and `return_count=True`, breaking tuple unpacking.
3. **SQLite `PRAGMA foreign_keys=ON` missing** (`scholarai/storage/__init__.py:19-24`): `ForeignKey("notebooks.id", ondelete="SET NULL")` on `LearningPackage.notebook_id` (`scholarai/storage/models.py:577`) is silently ignored by SQLite.
4. **`get_course()` matches soft-deleted courses** (`scholarai/storage/models.py:69-75`): queries `Course` without `Course.is_deleted == False` and loads all courses into Python on non-exact match.
5. **`_cascade_delete_chat_messages` fragile LIKE** (`scholarai/storage/models.py:799-811`): `sources LIKE :p_doc` (`%"1"%`) can false-match arbitrary text, misses integer `"document_id": 1`, and does not escape `%`/`_` in `target.title`.
6. **`_ensure_course()` raises instead of creating** (`scholarai/ingest/pipeline.py:30-37`): docstring states "Get or create a Course", but line 36 raises `ValueError`. Causes all 4 tests in `tests/test_pipeline.py` to fail.
7. **Reading note anchor format mismatch** (`tests/test_reading_notes.py:98` vs `scholarai/api/routers/reading.py:265`, `reading_sync.py:77`): test expects `#doc{doc_id}-p1`, code writes `#{note.document_id}-n{note.id}`.

### RAG & Ingestion Pipeline (`scholarai/rag/`, `scholarai/ingest/`)
8. **Undefined `logger` on duplicate upload** (`scholarai/ingest/pipeline.py:156`): calls `logger.warning(...)` without importing/defining `logger`, causing `NameError` when a duplicate is detected.
9. **Dangling SQLite row on duplicate upload** (`scholarai/ingest/pipeline.py:105-157`): deletes old LanceDB chunks and commits `Document(status="indexed")` before running duplicate check at lines 142-157. Returning `"duplicate"` leaves a `Document` row with `status="indexed"` and 0 chunks.
10. **CRAG rewrite loop broken with multi-hop** (`scholarai/rag/graph.py:72`, `rewriter.py:23`, `retriever.py:101-116`): `rewrite` sets `state["search_query"]`, but `retrieve` checks `if sub_queries:` first and re-runs the original `sub_queries`.
11. **Skip-retrieval routes marked ungrounded** (`scholarai/rag/graph.py:19,24-25`, `scholarai/api/rag_service.py:182,196`): `{"mermaid", "mindmap", "plantuml"}` skip `verify`, leaving `state["grounded"]` unset (`False`). `rag_service.py` treats valid diagrams as ungrounded.
12. **`data_qa` / `analyze_data` dead code** (`scholarai/rag/prompts.py:16`, `scholarai/rag/nodes/data_analyzer.py:21`, `scholarai/rag/nodes/router.py:37-38`): `data_qa` is never wired in `graph.py` or `generator.py:27-38` (`_ROUTE_PROMPTS`), and `router.py` silently downgrades `data_qa` to `quick_qa`.
13. **`stream_ask` diverges from `graph.py`** (`scholarai/api/rag_service.py:394-397`): manually runs `route_query -> retrieve -> rerank -> verify`, skipping `decompose` (no multi-hop in streaming) and CRAG `rewrite`.
14. **BM25-only hits penalized in confidence** (`scholarai/storage/vectors.py:310`, `scholarai/api/rag_service.py:56`): `vectors.py` sets `_distance = None` for BM25-only hits; `rag_service.py` maps `None` to `0.0` similarity.
15. **BM25 search missing `prefilter=True`** (`scholarai/storage/vectors.py:291`): `fq.where(where_clause)` lacks `prefilter=True` (unlike vector search at lines 178, 281).
16. **Uncaught LLM calls & brittle JSON parsing in RAG nodes**: `verifier.py:58-73,101-108` and `rewriter.py:20` have no `try/except` around `llm.invoke()`. `decomposer.py:35-36` and `verifier.py:38-47` fail if LLM wraps JSON in prose/fences, silently wiping `state["retrieved"] = []` in `verifier.py`.

### Backend API & Frontend Integration (`scholarai/api/`, `frontend/src/`)
17. **SPA catch-all shadows `/api/*` 404s** (`scholarai/api/app.py:213-215`): `app.frontend("/", directory=str(frontend_dist))` intercepts unmatched `/api/*` paths (verified live on `/api/models` and `/api/nonexistent-route-404-check`), returning `200 OK` HTML instead of `404` JSON. Breaks `tests/api/test_app.py::test_404_handler` and causes `frontend/src/app/lib/api/client.ts:21` (`res.json()`) to throw `SyntaxError`.
18. **SSE streaming drops trailing events & saves failed streams**:
    - `frontend/src/app/lib/api/ask.ts:105-124` and `frontend/src/app/lib/api/study.ts:165-183` split only on `"\n\n"` and do not flush `decoder.decode()` or trailing `buffer` on `done`.
    - `scholarai/api/routers/ask.py:78-81` persists partial `parts` in `finally:` even when `stream_ask` raised an `error` mid-stream.
19. **6 TypeScript errors in 4 frontend files** (`npx tsc --noEmit`):
    - `frontend/src/app/components/DiagramViewer.tsx:208` (TS2322: `style` prop invalid on `TransformWrapper`).
    - `frontend/src/app/components/scratchpad/ScratchpadExcalidraw.tsx:29` (TS7006: `api` implicitly `any`).
    - `frontend/src/app/pages/Whiteboards.tsx:141` (TS2322: `string | null | undefined` passed to `deletedAt?: string`).
    - `frontend/src/app/pages/onboarding/OnboardingProviderPage.tsx:362,378,400` (TS2367 x3: `"openai_compat"` compared against `"gemini" | "groq"`).
20. **Unawaited/untracked background tasks in lifespan** (`scholarai/api/app.py:51-53`): `asyncio.create_task(warmup_embedding_cache())` and `asyncio.create_task(start_backup_scheduler())` drop task references and do not cancel/await on shutdown.
21. **Internal exception leak in 500 handler** (`scholarai/api/app.py:159-165`): `unhandled_error_handler` returns `str(exc)` directly to clients.

### Test Suite Failures (Not Covered Above)
22. `tests/test_pymupdf.py:3`: top-level `fitz.open(...)` on missing local file breaks pytest collection.
23. `tests/test_extraction.py:3`: ad-hoc `test_extract(pdf_path)` lacks `pdf_path` fixture.
24. `tests/test_ocr_optimizations.py:15,30`: imports nonexistent `extract_table_markdowns` from `scholarai.ingest.tables` (only `extract_tables` exists).
25. `tests/test_lifespan.py:5-10`: `async def test()` missing `@pytest.mark.anyio` (or `pytest-asyncio`).
26. `tests/test_multihop.py` & `tests/test_retrieval.py`: tests hang/fail on live Ollama because `reranker.get_llm`, `rewriter.get_llm`, and `metadata_extractor.get_llm` are not patched; `test_multihop.py:147` asserts `all_retrieved == retrieved` which breaks after `rerank` truncates to `top_k`.

---

## 3. Missing Pieces

1. **Missing Ollama models vs `config/default.toml`**: `qwen3-embedding:0.8b` and `qwen2.5vl:3b` are configured as defaults (`config/default.toml:10,13`) and in `ui_settings.json` (`GET /api/settings`), but neither is present in `ollama list`.
2. **CLI commands are stubs** (`scholarai/cli.py:45-52,70-79`): `ingest` and `export-notes` only print messages or create directories without invoking `ingest_path` or export logic.
3. **Missing indexes on 17 `course` columns** (`scholarai/storage/models.py`): `decks`, `quizzes`, `notebooks`, `diagrams`, `mindmaps`, `whiteboards`, `difference_tables`, `revisions`, `concepts`, `dep_concepts`, `question_papers`, `pyq_questions`, `topic_stats`, `learning_packages`, `learning_paths`, `exam_sessions`, `chat_sessions`.
4. **Missing migration columns & indexes in `_ensure_columns()`** (`scholarai/storage/__init__.py:168-230`): `whiteboards` omits `concept_id`, `source`, `status`, `updated_at`; `ALTER TABLE ... ADD COLUMN` does not create indexes for newly added indexed columns.
5. **Stale `.data/scholar.db`**: `.data/scholar.db` has 0 tables (active DB is `data/scholar.db`).
6. **Unimplemented `127.0.0.1:3000` CORS origin** (`scholarai/api/app.py:68-84`): `localhost:3000` is allowed, `127.0.0.1:3000` is missing.
7. **Live browser E2E coverage**: Chrome remote debugging (`DevToolsActivePort`) was unavailable, so runtime DOM/console verification could not run.

---

## 4. Improvements

1. **Decouple core from FastAPI**: move `_load` (UI settings) and `_build_generation_prompt` out of `scholarai/api/` into `scholarai/config.py` and `scholarai/rag/` so `scholarai/llm/`, `scholarai/ingest/`, and `scholarai/rag/` have zero `fastapi` dependency.
2. **Fix `config/default.toml` & settings fallback**: align default embedding model with installed/documented model (`qwen3-embedding:0.6b` or `8b`), and read `scholarai/api/routers/settings.py:92-93` fallback from `config/default.toml` instead of hardcoding `"qwen3:8b"`.
3. **Add SQLite concurrency & integrity pragmas**: enable `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, and a thread lock around `_engine`/`_session_factory` initialization (`scholarai/storage/__init__.py:19-31`).
4. **Fix N+1 queries**: eager-load `Deck.cards` via `selectinload` in `activity_service.py:124-128`, `knowledge_service.py:228-234`, `export_service.py:333-335`, and batch vector lookups in `detect_overlapping_document` (`vectors.py:472-484`).
5. **Clean up `vectors.py` deprecations & error handling**: replace `_db().table_names()` (`vectors.py:53`) with `_db().list_tables().tables`, log exceptions instead of silent `except Exception:` blocks, and remove unused `scholarai/storage/__init__.py:34` `get_db()`.
6. **Guard `/api/*` 404s before SPA fallback**: register an explicit `/api/{path:path}` 404 JSON handler before `app.frontend(...)` in `scholarai/api/app.py`.
7. **Add `tsc --noEmit` to frontend build/CI**: update `frontend/package.json` `build` script (or add a `typecheck` CI step) so TypeScript errors are not masked by `vite build`.
8. **Fix `UsageRecord`/`ProviderConfig` & embedding cache**: replace deprecated `datetime.utcnow` with timezone-aware UTC defaults, handle concurrent `IntegrityError` in `set_cached_embedding`, and avoid committing on read in `get_cached_embedding`.
