# Scholar-AI Current Architecture

**Branch:** `migration/phase-0-baseline`  
**Date:** 2027-01-01  
**Status:** Current authoritative Python architecture (pre-Rust)

## High-Level Stack

- **Runtime:** Python 3.12 (`pyproject.toml`, `hatchling.build`), managed with `uv`
- **API & CLI:** FastAPI (`scholarai/api/app.py`, `scholarai/api/routers/`) and Typer (`scholarai/cli.py`)
- **RAG Orchestration:** LangGraph (`scholarai/rag/graph.py`, `scholarai/rag/teach_graph.py`) and LangChain (`scholarai/rag/nodes/`)
- **Persistence:** SQLAlchemy 2.0 + SQLite (`.data/scholar.db`, `scholarai/storage/models.py`) and LanceDB (`.data/lancedb/`, `scholarai/storage/vectors.py`)
- **LLM & Embeddings:** Ollama and cloud providers via `scholarai/llm/routing.py` and `scholarai/llm/providers/`
- **Frontend:** React + Vite + TypeScript in `frontend/` (served by FastAPI or Vite dev server)

## Data Flow

### Ingestion Pipeline (`scholarai/ingest/pipeline.py`)
```text
File Path ─▶ _hash_file (SHA-256) ─▶ SQLite Document check
  ─▶ load_document() (loaders.py: PyMuPDF / markdown / ThreadPoolExecutor OCR+vision+tables)
  ─▶ chunk_pages() (chunker.py: paragraph budget + sliding window)
  ─▶ embeddings.embed_documents() (Ollama / cloud)
  ─▶ detect_overlapping_document() (vectors.py)
  ─▶ SQLite Document upsert + LanceDB add_chunks()
  ─▶ metadata_extractor.extract() (LLM quick_qa)
```

### Retrieval & RAG Pipeline (`scholarai/rag/graph.py`)
```text
Query ─▶ route_query (router.py)
  ├─▶ direct generate (generator.py)
  └─▶ decompose (decomposer.py)
        ─▶ retrieve (retriever.py -> vectors.hybrid_search: LanceDB vector + BM25 + RRF)
        ─▶ rerank (reranker.py -> LLM quick_qa scoring)
        ─▶ verify (verifier.py -> sentence split + LLM grounding)
        ─▶ [CRAG loop: rewrite (rewriter.py), max 3]
        ─▶ generate / analyze_data
```
