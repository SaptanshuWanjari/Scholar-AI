# Agent 3: RAG & Ingestion Pipeline Fixes

## Goal
Fix ingestion `NameError` and duplicate-order bug, `_ensure_course`, CRAG rewrite loop with multi-hop, skip-retrieval groundedness, `data_qa` dead code, `stream_ask` divergence, BM25 similarity scoring, and FastAPI coupling in core modules.

## Owned Files
- `scholarai/ingest/pipeline.py`
- `scholarai/ingest/loaders.py`
- `scholarai/rag/graph.py`
- `scholarai/rag/nodes/router.py`
- `scholarai/rag/nodes/retriever.py`
- `scholarai/rag/nodes/rewriter.py`
- `scholarai/rag/nodes/verifier.py`
- `scholarai/rag/nodes/decomposer.py`
- `scholarai/rag/nodes/reranker.py`
- `scholarai/rag/nodes/generator.py`
- `scholarai/rag/nodes/data_analyzer.py`
- `scholarai/llm/__init__.py`
- `scholarai/api/rag_service.py`

---

## Errors & Exact Fixes

### 1. Undefined `logger` & dangling SQLite doc on duplicate in `pipeline.py`
- **Where**: `scholarai/ingest/pipeline.py:105-157`
- **Root cause**:
  - `logger.warning(...)` at `:156` raises `NameError` (`logger` never imported/defined).
  - Old chunks are deleted and `Document(status="indexed")` is committed at `:105-132` *before* `detect_overlapping_document` runs at `:142-157`. Returning `"duplicate"` leaves a `Document` row with `status="indexed"` and 0 chunks.
  - No `if not chunks:` guard before `embed_documents(chunk_texts)` at `:135-137`.
- **Fix**:
  1. Define `logger = logging.getLogger(__name__)` at module top.
  2. Guard `if not chunks: return "no-content"` right after `chunk_pages(pages)`.
  3. Embed chunks and run `detect_overlapping_document(..., exclude_doc_id=existing.id if existing else None)` *before* deleting old chunks or inserting/committing the new `Document` row.

### 2. `_ensure_course()` raises instead of creating
- **Where**: `scholarai/ingest/pipeline.py:30-37`
- **Root cause**: Docstring says "Get or create a `Course` by name", but line 36 raises `ValueError(f"Course '{name}' does not exist.")`. Breaks all 4 tests in `tests/test_pipeline.py`.
- **Fix**: Create and flush `Course(name=name)` when `not c`:
  ```python
  if not c:
      c = Course(name=name)
      session.add(c)
      session.flush()
  ```

### 3. CRAG `rewrite` loop ignored when `sub_queries` present
- **Where**: `scholarai/rag/graph.py:72`, `scholarai/rag/nodes/rewriter.py:23`, `scholarai/rag/nodes/retriever.py:101-117`
- **Root cause**: `rewrite` updates `state["search_query"]`, but `retrieve` checks `if sub_queries:` first and re-runs the original `sub_queries`, ignoring `search_query`.
- **Fix**: In `rewriter.py`, clear `state["sub_queries"] = []` (or in `retriever.py`, check `if state.get("loop_count", 0) > 0 and state.get("search_query"):` before `if sub_queries:`) so rewritten queries actually execute.

### 4. Skip-retrieval routes (`mermaid`, `mindmap`, `plantuml`) marked ungrounded
- **Where**: `scholarai/rag/graph.py:19,24-25`, `scholarai/api/rag_service.py:182,196`
- **Root cause**: Direct edge `router -> generate` bypasses `verify`, leaving `state["grounded"]` unset (`False`). `rag_service.py` then treats valid diagram responses as ungrounded.
- **Fix**: Set `grounded: True` for `_SKIP_RETRIEVAL_ROUTES` in `router.py` or `generator.py` (or treat `_SKIP_RETRIEVAL_ROUTES` as grounded in `rag_service.py`), so `strict` and `fallback` RAG modes do not overwrite or reject valid diagrams.

### 5. `data_qa` / `analyze_data` dead code
- **Where**: `scholarai/rag/prompts.py:16`, `scholarai/rag/nodes/data_analyzer.py:21`, `scholarai/rag/nodes/router.py:37-38`, `scholarai/rag/graph.py`
- **Root cause**: `router.py` downgrades `data_qa` to `quick_qa` because `graph.py` and `generator.py:27-38` never wire `data_qa` / `analyze_data`.
- **Fix**: Either wire `"data_qa"` -> `analyze_data` node in `graph.py` (conditional edge from `router` or `verify`) and `_ROUTE_PROMPTS` in `generator.py`, OR remove the dead `data_qa` / `data_analyzer.py` path cleanly if unused.

### 6. `stream_ask` diverges from `graph.py` & BM25 similarity = 0.0
- **Where**: `scholarai/api/rag_service.py:56,394-397`
- **Root cause**:
  - `stream_ask` skips `decompose` and CRAG `rewrite` loop.
  - BM25-only hits have `_distance = None` (`vectors.py:310`), which `rag_service.py:56` converts to `0.0` similarity.
- **Fix**:
  1. Reuse `get_rag_app()` (or run `decompose` + CRAG loop) in `stream_ask` up to `generate`, then stream generation tokens.
  2. When `_distance is None` (BM25-only hit), assign a sensible floor/RRF-derived similarity instead of `0.0` (or compute `1.0 - min(dist, 1.0)` only when `_distance is not None`).

### 7. Resilient LLM calls & JSON parsing in RAG nodes
- **Where**: `scholarai/rag/nodes/verifier.py:38-47,58-73,101-108`, `rewriter.py:20`, `decomposer.py:35-36`, `router.py:33-34`, `reranker.py:65-66`
- **Fix**:
  1. Extract one shared `_parse_json_object(text: str) -> dict | None` helper (stripping markdown code fences + regex `{...}` fallback) and use it in `verifier.py` and `decomposer.py`.
  2. Wrap `llm.invoke()` in `verifier.py` and `rewriter.py` with `try/except Exception as exc: logger.warning(...)` and safe fallback.
  3. Log warnings in `decomposer.py`, `router.py`, and `reranker.py` instead of silent `except Exception: pass`.

### 8. Decouple core `llm` & `rag` from `scholarai.api` (`fastapi`)
- **Where**: `scholarai/llm/__init__.py:58,88,100,109,121,132`, `scholarai/rag/nodes/generator.py:11,47`
- **Fix**: Move UI settings JSON load/save helper (`_load`) into `scholarai/config.py` (re-export in `api/routers/settings.py`) and move `_build_generation_prompt` into `scholarai/rag/prompts.py` (or `generator.py`).

---

## Verification
```bash
uv run pytest tests/test_pipeline.py tests/test_multihop.py tests/test_retrieval.py tests/test_chunker.py -v
```
