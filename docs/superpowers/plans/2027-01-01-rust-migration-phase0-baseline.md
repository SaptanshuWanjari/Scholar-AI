# Phase 0 Implementation Plan: Repository Mapping and Performance Baseline

Source spec: [2027-01-01-rust-migration-design.md](file:///home/saptanshu/MyFiles/Projects/study-cli/docs/superpowers/specs/2027-01-01-rust-migration-design.md)  
Branch: `migration/phase-0-baseline` (branch from `main` or `migration/planning`)  
Prompts used: `.agents/analysis.prompt.md`, `.agents/performance_investigation.prompt.md`

## Overview

Map the existing `scholarai/` codebase, record current architecture and module contracts, and establish reproducible performance baselines separating CPU-bound Python work from Ollama/cloud LLM inference and disk/database I/O. No Rust code is written in Phase 0.

## Unit Order and Dependency Graph

```text
[P0-1: Repository & Architecture Map]  ──┐
                                         ├──▶ [P0-3: Profiling Harness & Baseline Run] ──▶ [P0-4: Bottleneck Decision & Gate]
[P0-2: Synthetic Benchmark Dataset]    ──┘
```

- `P0-1` and `P0-2` are independent and can run in parallel.
- `P0-3` depends on `P0-1` (target stages) and `P0-2` (deterministic dataset).
- `P0-4` depends on `P0-3` (measured numbers).

### Files Touched
- `docs/migration/repository-map.md` (`P0-1`)
- `docs/architecture/current-architecture.md` (`P0-1`)
- `tests/fixtures/bench/` or `scripts/bench_baseline.py` (`P0-2`, `P0-3`)
- `docs/migration/performance-baselines.md` (`P0-3`, `P0-4`)
- `docs/migration/migration-status.md` (`P0-4`)

---

## Task P0-1: Map Existing `scholarai/` Architecture and Callers

**Dependencies:** None  
**Files touched:** `docs/migration/repository-map.md`, `docs/architecture/current-architecture.md`  
**Role prompt:** `.agents/analysis.prompt.md`

**Acceptance criteria:**
- [ ] Document entry points (`scholarai/cli.py`, `scholarai/api/app.py`, `scholarai/api/routers/`).
- [ ] Document ingestion flow (`scholarai/ingest/pipeline.py`, `loaders.py`, `ocr.py`, `tables.py`, `chunker.py`, `metadata_extractor.py`).
- [ ] Document retrieval and RAG flow (`scholarai/storage/vectors.py`, `scholarai/rag/graph.py`, `scholarai/rag/nodes/`).
- [ ] Document persistence (`scholarai/storage/models.py`, SQLite `.data/scholar.db`, LanceDB `.data/lancedb/`).
- [ ] For every candidate module (chunking, text normalization, vector/BM25/RRF post-processing, metadata transforms), record: location, responsibility, dependencies, I/O contract, callers, test coverage, and suspected vs measured bottlenecks.

**Verification:**
- [ ] Unit: `uv run pytest` passes unchanged (152 tests collected baseline).
- [ ] Live: Cross-check every documented symbol and file path against `scholarai/` with `rg`.

---

## Task P0-2: Create Deterministic Synthetic Benchmark Dataset

**Dependencies:** None  
**Files touched:** `tests/fixtures/bench/` (synthetic markdown, text, unicode, long docs; no private study files)

**Acceptance criteria:**
- [ ] Dataset covers small, medium, and large documents, Unicode/emoji, heavy punctuation, and multi-page structure.
- [ ] SHA-256 checksums are recorded for all fixture files.
- [ ] Zero private or sensitive user documents are included.

**Verification:**
- [ ] Unit: Fixture checksum script reproduces identical SHA-256 hashes.

---

## Task P0-3: Build Profiling Script and Record Baselines

**Dependencies:** `P0-1`, `P0-2`  
**Files touched:** `scripts/bench_baseline.py`, `docs/migration/performance-baselines.md`  
**Role prompt:** `.agents/performance_investigation.prompt.md`

**Acceptance criteria:**
- [ ] Measure separately: file discovery/hash, PDF/text extraction (`loaders.py`), chunking (`chunker.py`), embedding call (mocked vs live Ollama), LanceDB insert/search (`vectors.py`), and end-to-end ingestion/query.
- [ ] Record warm-up count, iteration count, median and P95 latency, peak RSS memory, CPU utilization, OS/kernel, CPU model, RAM, Python version, and git commit hash.
- [ ] Explicitly separate Ollama/model inference time from Python CPU time.

**Verification:**
- [ ] Live: Run `uv run python scripts/bench_baseline.py` twice and confirm variance is documented.
- [ ] Perf: Baseline report in `docs/migration/performance-baselines.md` contains all required fields from guide Section 8.

---

## Task P0-4: Phase 0 Exit Gate and Candidate Selection

**Dependencies:** `P0-3`  
**Files touched:** `docs/migration/performance-baselines.md`, `docs/migration/migration-status.md`

**Acceptance criteria:**
- [ ] Rank candidate modules by measured CPU % of non-inference runtime.
- [ ] Confirm at least one pure-CPU bottleneck justifies Phase 2, OR explicitly record that CPU overhead is negligible and halt further migration.
- [ ] Human review sign-off before starting Phase 1/2 implementation.

**Verification:**
- [ ] Live: `uv run pytest` passes with zero modifications to `scholarai/`.
