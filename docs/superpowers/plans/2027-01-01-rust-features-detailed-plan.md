# Detailed Plans: Scholar-AI Rust Features & Next-Phase Extensions

**Date:** 2027-01-01  
**Base Branch:** `main` (post-merge of `migration/overlap-batching`, `eddf5ca`)  
**Governing Rules:** `AGENTS.md` (incremental migration, Python reference preserved, no silent fallback, ≥20% benchmark gate, `cargo fmt` / `clippy` / `cargo test` / `pytest`)

---

## Feature 1: Text Chunking (`scholar-text` + `chunk_pages`)

### Current State (Shipped & Default `"rust"`)
- **Rust crate:** `rust/crates/scholar-text/src/lib.rs` (`ChunkConfig`, `chunk_text`, `chunk_texts_batch`)
- **PyO3 binding:** `rust/crates/scholar-python/src/lib.rs` (`chunk_text`, `chunk_texts_batch` using `Vec<PyBackedStr>` + `py.detach`)
- **Python caller:** `scholarai/ingest/chunker.py` (`chunk_pages`, `_load_rust_chunker`, `_token_budget_chunks` reference)
- **Config / Rollback:** `[chunking] backend = "rust"` in `config/default.toml` and `ChunkingConfig` in `scholarai/config.py`
- **Verified baseline:** `1.92×` (`medium_lecture.md`, `0.0660 ms → 0.0343 ms`), `1.93×` (`large_corpus.txt`, `0.6586 ms → 0.3421 ms`)

### Detailed Evolution Plan

| Task | Scope & Changes | Files Touched | Acceptance & Verification |
| --- | --- | --- | --- |
| **T1.1: Zero-copy / reduced-alloc batching** | Avoid intermediate `Vec<String>` allocations where possible; pre-size `chunks` from `text.len() / budget`; keep exact Unicode scalar length semantics (`char` count for non-ASCII, `len()` for ASCII). | `rust/crates/scholar-text/src/lib.rs` | `tests/differential/test_chunker_diff.py` exact parity; `cargo bench -p scholar-text --bench chunker` shows ≥10% pure-Rust improvement or no regression. |
| **T1.2: Academic structure-aware splitters (F6)** | Add optional structural boundary markers (`_UNIT_HEADER_RE` / `_CO_LINE_RE` equivalent) in `scholar-text` behind a new config struct `AcademicChunkConfig`, keeping `chunk_text` contract untouched. | `rust/crates/scholar-text/src/lib.rs`, `rust/crates/scholar-python/src/lib.rs`, `scholarai/ingest/chunker.py` | Differential test against Python regex reference on syllabus/CO fixtures; `cargo test --workspace` + `proptest`. |
| **T1.3: Multi-doc `rayon` parallelism gate** | Benchmark `chunk_texts_batch` on bulk re-indexing (100+ documents / >10 MB). Only add `rayon` `par_iter` if single-threaded `chunk_texts_batch` exceeds 5 ms and parallel version beats it by ≥20% without hurting small-batch latency. | `rust/crates/scholar-text/Cargo.toml`, `rust/crates/scholar-text/src/lib.rs`, `scripts/bench_chunker.py` | `scripts/bench_chunker.py` + `docs/migration/performance-baselines.md` updated. |

---

## Feature 2: Duplicate & Overlap Detection (`scholar-retrieval` + `detect_overlapping_doc`)

### Current State (Shipped & Default `"rust"`)
- **Rust crate:** `rust/crates/scholar-retrieval/src/lib.rs` (`detect_overlapping_doc`, `inv_norm`)
- **PyO3 binding:** `rust/crates/scholar-python/src/lib.rs` (`detect_overlapping_doc` with `queries: Vec<Vec<f32>>`, `corpus_vecs: Vec<Vec<f32>>`, `corpus_doc_ids: Vec<i64>`, `py.detach`)
- **Python caller:** `scholarai/storage/vectors.py` (`detect_overlapping_document`)
- **Config / Rollback:** `[duplicate_detection] backend = "rust"` in `config/default.toml` and `DuplicateDetectionConfig` in `scholarai/config.py`
- **Verified baseline:** `15.47×` kernel speedup (`161.01 ms → 10.41 ms` on `100×500`); E2E `ingest_file` `5.39×` (`medium_lecture.md`) / `33.89×` (`large_corpus.txt`, no Ollama).
- **Known bottleneck:** Peak Python traced memory on `100×500` is `1115.22 KB` (vs `144.63 KB` Python) due to LanceDB `to_list()` + `Vec<Vec<f32>>` conversion across PyO3.

### Detailed Evolution Plan

| Task | Scope & Changes | Files Touched | Acceptance & Verification |
| --- | --- | --- | --- |
| **T2.1: Flat contiguous matrix API** | Add `detect_overlapping_doc_flat(queries_flat: &[f32], corpus_flat: &[f32], dim: usize, corpus_doc_ids: &[i64], ...)` in `scholar-retrieval` so inner loop reads contiguous `dim`-sized slices instead of chasing `Vec<Vec<f32>>` pointers. | `rust/crates/scholar-retrieval/src/lib.rs`, `rust/crates/scholar-python/src/lib.rs` | Unit tests for `dim == 0`, length mismatch (`len % dim != 0`), NaN/Inf/zero-norm; Criterion bench comparing nested vs flat. |
| **T2.2: Arrow / NumPy zero-copy ingestion path** | In `scholarai/storage/vectors.py`, read LanceDB query results via `q.to_arrow()` (or contiguous buffer) instead of `q.to_list()` when `backend == "rust"`, passing flat buffer to `scholar_rust`. | `scholarai/storage/vectors.py`, `rust/crates/scholar-python/src/lib.rs` | `scripts/bench_overlap.py` verifies peak Python traced memory drops significantly (<300 KB) and `tests/differential/test_overlap_diff.py` passes. |
| **T2.3: Pairwise PYQ repetition clustering (F6)** | Add `cluster_similar_vectors(vecs_flat: &[f32], dim: usize, threshold: f64) -> Result<Vec<Vec<usize>>>` in `scholar-retrieval` (e.g. `cosine >= 0.85` for PYQ repetition detection) with deterministic cluster ordering. | `rust/crates/scholar-retrieval/src/lib.rs`, `rust/crates/scholar-python/src/lib.rs`, `tests/differential/` | Differential test vs Python pairwise cosine clustering; release benchmark on 500–2000 questions. |
| **T2.4: `rayon` parallel query scan (large corpus)** | When `queries.len() * corpus_vecs.len()` exceeds threshold (e.g., >50,000 pairs), parallelize outer query loop and merge per-thread `(doc_id, count, min_first_seq)` deterministically. | `rust/crates/scholar-retrieval/Cargo.toml`, `rust/crates/scholar-retrieval/src/lib.rs` | Differential test confirms identical tie-breaking to sequential `detect_overlapping_doc`. |

---

## Feature 3: Shared Core & PyO3 Bridge (`scholar-core` + `scholar-python`)

### Current State
- **`scholar-core`:** `rust/crates/scholar-core/src/lib.rs` (`ScholarError::InvalidConfig`, `Result<T>`)
- **`scholar-python`:** `rust/crates/scholar-python/src/lib.rs` (`ping`, `chunk_text`, `chunk_texts_batch`, `detect_overlapping_doc`)
- **CI:** `.github/workflows/ci.yml` runs `cargo fmt --check`, `cargo clippy -- -D warnings`, `cargo test --workspace`, `maturin develop --release`, `uv run pytest -q`.

### Detailed Evolution Plan

| Task | Scope & Changes | Files Touched | Acceptance & Verification |
| --- | --- | --- | --- |
| **T3.1: Structured `tracing` diagnostics** | Add `tracing` spans/events in `scholar-text` and `scholar-retrieval` (batch sizes, skipped invalid vectors) per `AGENTS.md`, without allocating in hot loops. | `rust/Cargo.toml`, `rust/crates/scholar-core/`, `rust/crates/scholar-text/`, `rust/crates/scholar-retrieval/` | `cargo clippy --workspace --all-targets -- -D warnings` clean; no overhead in Criterion release benchmarks. |
| **T3.2: Expanded error taxonomy** | Extend `ScholarError` (`DimensionMismatch`, `InvalidInput`) and map cleanly to `PyValueError` in `scholar-python::to_py_err`. | `rust/crates/scholar-core/src/lib.rs`, `rust/crates/scholar-python/src/lib.rs` | `cargo test --workspace` + Python error-mapping tests in `tests/test_rust_scaffold.py`. |
| **T3.3: Benchmark CI regression check (non-blocking)** | Add optional GitHub Actions job or script check to run `scripts/bench_chunker.py` and `scripts/bench_overlap.py` on PRs touching `rust/` and post summary. | `.github/workflows/ci.yml`, `scripts/` | CI green on `main` and PRs. |

---

## Feature 4: Candidate Python Kernels (Gated by Profiling)

Per `AGENTS.md` and Phase 6 re-profiling (`docs/migration/performance-baselines.md`):

1. **RRF Fusion (`hybrid_search` in `scholarai/storage/vectors.py`):**
   - **Current cost:** `0.1335 ms` for `200×200`.
   - **Plan:** Do **not** migrate unless retrieval result sets scale to >5,000 items per query and profiling shows RRF >2 ms.
2. **PDF Loading (`load_pdf` in `scholarai/ingest/loaders.py`):**
   - **Current cost:** `86.6 ms` (3.6 KB PDF) / `609.4 ms` (`dense_10p.pdf`), dominated by PyMuPDF C calls.
   - **Plan:** Do **not** migrate to Rust; optimize via PyMuPDF flags/batching in Python if needed.
3. **Curriculum / Bloom / Syllabus Graphs (`PaperAuditGraph`, `AnalyticsGraph`):**
   - **Plan:** Implement in Python/LangGraph first; only extract pure-CPU scoring/matrix kernels into `scholar-retrieval` after Python baseline benchmarks show a >5 ms CPU bottleneck.

---

## Execution & Gate Checklist (Per `AGENTS.md`)

For every task above before promotion:
1. Document input/output contract in `docs/migration/`.
2. Implement pure-Rust kernel + unit/`proptest` tests (`scholar-core` / `scholar-text` / `scholar-retrieval`).
3. Expose batch-oriented PyO3 binding (`scholar-python`) with `py.detach`.
4. Preserve Python reference implementation + explicit `backend` config switch (no silent fallback).
5. Pass differential tests (`tests/differential/`) and release benchmarks (≥20% speedup gate).
6. Run full required checks:
   ```bash
   cargo fmt --manifest-path rust/Cargo.toml --all -- --check
   cargo clippy --manifest-path rust/Cargo.toml --workspace --all-targets -- -D warnings
   cargo test --workspace --manifest-path rust/Cargo.toml
   uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml
   uv run pytest -q
   ```
