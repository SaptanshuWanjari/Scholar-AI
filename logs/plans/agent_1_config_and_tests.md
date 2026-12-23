# Agent 1: Config & Test Suite Fixes

## Goal
Align default Ollama model config with available/documented models and fix all broken test collection, fixture, mocking, and async issues in `tests/`.

## Owned Files
- `config/default.toml`
- `scholarai/config.py`
- `tests/test_pymupdf.py`
- `tests/test_extraction.py`
- `tests/test_ocr_optimizations.py`
- `tests/test_lifespan.py`
- `tests/test_multihop.py`
- `tests/test_retrieval.py`
- `tests/test_reading_notes.py`
- `tests/conftest.py`

---

## Errors & Exact Fixes

### 1. Missing default embedding model (`qwen3-embedding:0.8b` -> `404` in Ollama)
- **Where**: `config/default.toml:10`, `scholarai/config.py:29`
- **Root cause**: `default.toml` and `ModelsConfig.embedding` default to `"qwen3-embedding:0.8b"`, which does not exist in Ollama (`ollama list` has `qwen3-embedding:0.6b` and `qwen3-embedding:8b`).
- **Fix**:
  1. Update `config/default.toml:10` to `embedding = "qwen3-embedding:0.6b"` (or `"qwen3-embedding:8b"` to match `tests/conftest.py:15`; choose `0.6b` for fast local default and update `conftest.py` to match, or vice versa — keep `default.toml`, `config.py`, and `conftest.py` identical).
  2. Update `scholarai/config.py:29` `ModelsConfig.embedding` default to match `default.toml`.
  3. Remove duplicate `max_concurrent_llm: int = 5` field in `scholarai/config.py:84-85` (`RetrievalConfig`).
  4. Note: If local `data/ui_settings.json` exists on disk with `"embeddingModel": "qwen3-embedding:0.8b"`, document updating it via `PUT /api/settings` or deleting stale key.

### 2. `tests/test_pymupdf.py` aborts pytest collection
- **Where**: `tests/test_pymupdf.py:3`
- **Root cause**: Module-level `fitz.open("data/uploads/86be6f2a_Microservices From Design to Deploy.pdf")` runs at import time and raises `FileNotFoundError`.
- **Fix**: Delete `tests/test_pymupdf.py` if it is a one-off debug script (check `git log` / contents first), OR wrap in a `def test_pymupdf_open(sample_pdf):` function using the `sample_pdf` fixture from `tests/conftest.py`.

### 3. `tests/test_extraction.py` missing `pdf_path` fixture
- **Where**: `tests/test_extraction.py:3`
- **Root cause**: Ad-hoc script defines `def test_extract(pdf_path):` where `pdf_path` is not a pytest fixture.
- **Fix**: Rename/rewrite to use `sample_pdf` fixture from `tests/conftest.py` (or convert to a `if __name__ == "__main__":` script / remove if redundant with `test_chunker.py` & `test_pipeline.py`).

### 4. `tests/test_ocr_optimizations.py` `ImportError`
- **Where**: `tests/test_ocr_optimizations.py:15,30`
- **Root cause**: Imports `extract_table_markdowns` from `scholarai.ingest.tables`, which only defines `extract_tables` (`scholarai/ingest/tables.py:56`) and `_summarize` (`scholarai/ingest/tables.py:43`).
- **Fix**: Inspect `scholarai/ingest/tables.py` and update `tests/test_ocr_optimizations.py` to import and test `extract_tables` (matching its actual return type and signature).

### 5. `tests/test_lifespan.py` async function unsupported by pytest
- **Where**: `tests/test_lifespan.py:5-10`
- **Root cause**: `async def test()` has no `@pytest.mark.anyio` decorator (`anyio` is installed; `pytest-asyncio` is not in `pyproject.toml`).
- **Fix**: Add `@pytest.mark.anyio` above `async def test()` (and `import pytest`).

### 6. `tests/test_multihop.py` & `tests/test_retrieval.py` hang/fail on unpatched LLM calls
- **Where**: `tests/test_multihop.py:36-41,66-71,93-98,123-128,147`, `tests/test_retrieval.py:70-74`
- **Root cause**:
  - Tests patch `router`, `decomposer`, `verifier`, `generator` `get_llm`, but omit `scholarai.rag.nodes.reranker.get_llm` (`reranker.py:60`), `scholarai.rag.nodes.rewriter.get_llm` (`rewriter.py:14`), and `scholarai.ingest.metadata_extractor.get_llm` (`metadata_extractor.py:38`).
  - `test_multihop.py:147` asserts `result["all_retrieved"] == result["retrieved"]`, which fails after `rerank` truncates `retrieved` to `top_k` or `verify` filters chunks.
- **Fix**:
  1. Patch `reranker.get_llm`, `rewriter.get_llm`, and `metadata_extractor.get_llm` in the affected tests (or create a shared monkeypatch fixture in those test files).
  2. Fix `test_multihop.py:147` to assert `all_retrieved` contains chunks from both hops (`len(result["all_retrieved"]) >= len(result["retrieved"])` and expected hop chunk IDs/texts present).

### 7. `tests/test_reading_notes.py` anchor format mismatch
- **Where**: `tests/test_reading_notes.py:98` vs `scholarai/api/routers/reading.py:265`, `scholarai/api/routers/reading_sync.py:77`
- **Root cause**: Test asserts `f"#doc{doc_id}-p1" in text`, while production code writes `f"#{note.document_id}-n{note.id}"`.
- **Fix**: Confirm intended anchor format in `reading.py:265` / `reading_sync.py:77` and update `tests/test_reading_notes.py:98` to assert the actual `f"#{doc_id}-n"` anchor format.

---

## Verification
```bash
uv run pytest tests/test_config.py tests/test_ocr_optimizations.py tests/test_lifespan.py tests/test_multihop.py tests/test_retrieval.py tests/test_reading_notes.py -v
uv run pytest --collect-only -q
```
