# Scholar-AI Repository Map (Phase 0)

**Date:** 2027-01-01  
**Role Prompt:** `.agents/analysis.prompt.md`  
**Baseline Test Suite:** `uv run pytest -q` → `130 passed, 22 skipped` (152 collected)

## 1. Entry Points and Core Layers

- **CLI:** `scholarai/cli.py` (`serve`, `ingest`, `reindex`, `export_notes`, `stats`).
- **FastAPI:** `scholarai/api/app.py` (`create_app`, `lifespan`), routers in `scholarai/api/routers/` (`ask`, `documents`, `courses`, `study`, `teach`, `search`, `exam`, `pyq`, `reading`, `reading_sync`, `knowledge`, `dependency`, `consistency`, `differences`, `whiteboards`, `learning_path`, `library`, `notebooks`, `jobs`, `trace`, `trash`, `backup`, `export`, `settings`, `providers`, `routing`, `usage`, `plugins`, `plugin_manager`, `prompts`, `prompt_enhancer`, `onboarding`, `dashboard`).
- **Configuration:** `scholarai/config.py` (`get_settings`, `ChunkingConfig`, `IngestConfig`, `RetrievalConfig`, `ModelsConfig`, `OllamaConfig`).

## 2. Candidate CPU-Bound Migration Areas

> Note: Suspected bottlenecks below are **unmeasured hypotheses** until `docs/migration/performance-baselines.md` records profiling data.

| Candidate | Location & Symbols | Responsibility | Dependencies | I/O Contract | Callers | Existing Tests | Suspected Bottleneck | Complexity / Risk |
|---|---|---|---|---|---|---|---|---|
| **Chunking** | `scholarai/ingest/chunker.py`: `chunk_pages`, `_token_budget_chunks`, `_sliding_window` | Paragraph-budget chunking + sliding window fallback | `get_settings()`, `Page` | `list[Page] -> list[dict]` (`page, heading, chunk_index, text, source_type, image_url, original_payload, csv_path`) | `scholarai/ingest/pipeline.py:_ingest_file_inner` | `tests/test_chunker.py`, `tests/test_pipeline.py` | Python string slicing/splitting loop on large corpora | **Low** complexity; pure CPU; low risk |
| **PDF Drawing & Text Extraction** | `scholarai/ingest/loaders.py`: `load_pdf`, `_process_job`, `_pdf_page_heading`, diagram bbox merge (`L149-225`); `tables.py` | PyMuPDF dict extraction, O(N^2) bbox merge loop, table extraction | `fitz` (PyMuPDF), `csv`, `hashlib` | `(Path, content_hash) -> list[Page]` | `scholarai/ingest/pipeline.py:_ingest_file_inner` | `tests/test_pymupdf.py`, `tests/test_drawings.py`, `tests/test_rect.py`, `tests/test_extraction.py` | Nested bbox merge loop (`while changed:`) and span traversal on dense vector PDFs | **Medium-High**; coupled to PyMuPDF C objects |
| **Vector / BM25 / RRF Post-Processing** | `scholarai/storage/vectors.py`: `hybrid_search` (RRF `L307-335`), `detect_overlapping_document` (`L461-507`); `scholarai/api/rag_service.py` | Fuse vector + FTS/BM25 results via RRF, sort, paginate; overlap check | `lancedb`, `collections.Counter` | `(vec_rows, fts_rows, top_k, offset) -> list[dict]` | `retriever.py:_execute_retrieval`, `pipeline.py`, `search.py` | `tests/test_lancedb.py`, `tests/test_retrieval.py`, `tests/rag/nodes/test_retriever.py` | RRF fusion on large `fetch_n`; `detect_overlapping_document` is N sequential LanceDB queries (I/O) | **Low** for RRF; **Medium** for batching LanceDB |
| **LLM Output & Sentence Parsing** | `scholarai/rag/nodes/verifier.py` (`_split_into_sentences`, `parse_json_object`), `reranker.py` (`_parse_scores`), `vision.py` (`_strip_json`), `api/parsers.py` | Regex sentence splitting, JSON fence stripping, flashcard/quiz parsing | `re`, `json` | `str -> list[str] / dict / list[dict]` | `verifier.verify`, `reranker.rerank`, `vision.describe_image`, `study` router | `tests/rag/nodes/test_verifier.py`, `tests/rag/nodes/test_reranker.py` | Regex backtracking on malformed outputs (likely dwarfed by LLM latency) | **Low**; minimal expected E2E gain |
| **Metadata / Compression / Hashing** | `scholarai/storage/models.py` (`CompressedJSON`), `pipeline.py` (`_hash_file`), `page_cache.py` (`image_hash`), `encryption.py` | Gzip+JSON SQLite BLOBs, SHA-256, Fernet crypto | `gzip`, `json`, `hashlib`, `cryptography` | `bytes/str/dict -> bytes/str` | ORM (`Whiteboard`), `pipeline.py`, `ocr.py`, `ProviderRegistry` | `tests/test_encryption.py`, `tests/test_page_cache.py` | Already C-backed (`zlib`, OpenSSL); Python JSON only for huge whiteboards | **Low**; unlikely bottleneck |
