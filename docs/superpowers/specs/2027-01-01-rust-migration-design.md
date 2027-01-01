# Scholar-AI Incremental Rust Migration Design

**Branch:** `migration/planning`  
**Date:** 2027-01-01  
**Status:** Proposed for review  
**Source Guide:** `.agents/scholar_ai_incremental_rust_migration_guide.md`

---

## 1. Objective and Scope

Introduce Rust into Scholar-AI incrementally to accelerate measured CPU-bound operations without destabilizing the existing Python 3.12 application (`scholarai/`). Python remains the orchestration, API (FastAPI), CLI (Typer), workflow (LangGraph/LangChain), persistence (SQLAlchemy/SQLite/LanceDB), and model-client (Ollama/cloud providers) layer.

This design covers the Phase 0–2 plan stack:
1. **Phase 0:** Repository mapping and reproducible performance baseline.
2. **Phase 1:** Isolated Rust Cargo workspace and PyO3/maturin extension scaffold.
3. **Phase 2:** First pure-CPU kernel migration template, controlled backend selection, differential testing, and release benchmarking.

Subsequent phases (Phase 3+ promotion and additional kernels) repeat Phase 2 only when post-migration re-profiling justifies them.

---

## 2. Repository Layout and Packaging Integration

The repository places the Python package at `scholarai/` (root `pyproject.toml` using `hatchling.build`), not `backend/app/`. To avoid disrupting existing Python packaging, CI, or `./start.sh`, Rust is integrated as a separate local extension package rather than replacing the root build backend.

```text
study-cli/
├── scholarai/                  # Authoritative Python application (hatchling)
│   ├── api/
│   ├── ingest/
│   ├── llm/
│   ├── rag/
│   ├── services/
│   ├── storage/
│   └── config.py
├── rust/                       # Cargo workspace (added in Phase 1)
│   ├── Cargo.toml
│   ├── Cargo.lock
│   └── crates/
│       ├── scholar-core/       # Shared types, config structs, thiserror enums (no PyO3)
│       ├── scholar-text/       # Pure CPU text/chunking kernels (no PyO3)
│       └── scholar-python/     # Thin PyO3 + maturin bindings -> module `scholar_rust`
│           └── pyproject.toml
├── docs/
│   ├── architecture/
│   ├── decisions/              # ADRs (ADR-001, ADR-002, ...)
│   └── migration/              # repository-map.md, performance-baselines.md, migration-status.md
├── tests/                      # Existing pytest suite + differential/integration tests
└── pyproject.toml              # Unchanged hatchling config
```

### Packaging Boundary
- `rust/crates/scholar-python/pyproject.toml` uses `maturin` to build the `scholar_rust` native extension into the active `uv` virtual environment (`uv run maturin develop` / `uv run maturin develop --release`).
- Pure Rust logic resides in `scholar-core` and `scholar-text` with zero `pyo3` dependencies so `cargo test --workspace` and `cargo bench` run without Python.
- `scholarai/` imports `scholar_rust` only behind explicit configuration checks.

---

## 3. Sequential Phase Architecture and `.agents/` Prompt Mapping

Each phase ends in a verifiable gate and lives on its own branch (`migration/phase-0-baseline`, `migration/rust-workspace`, `migration/<kernel>`).

| Phase | Purpose | `.agents/` Prompts Used | Required Deliverables | Exit Gate |
|---|---|---|---|---|
| **Phase 0** | Map codebase and measure real bottlenecks before writing Rust | `analysis.prompt.md`, `performance_investigation.prompt.md` | `docs/migration/repository-map.md`, `docs/migration/performance-baselines.md`, `docs/architecture/current-architecture.md` | Repeatable baseline separating CPU work from Ollama/disk I/O; at least one measured CPU bottleneck identified |
| **Phase 1** | Establish Cargo workspace and PyO3/maturin build in `uv` | — | `rust/Cargo.toml`, `scholar-core`, `scholar-text`, `scholar-python`, `ADR-001`, `ADR-002`, smoke test in `tests/` | `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, `uv run maturin develop`, `uv run pytest` all pass |
| **Phase 2** | Migrate one small pure-CPU kernel with differential tests and benchmarks | `migration_analysis.prompt.md`, `rust_implementation.prompt.md`, `rust_reviewer.prompt.md`, `performance_investigation.prompt.md` | Behavioral contract, Rust crate implementation, thin PyO3 batch binding, config switch in `scholarai/config.py`, differential + edge-case tests, release Criterion + E2E benchmark report | Differential tests pass with exact parity; release benchmarks show ≥20% speedup on targeted op with no unexplained memory regression; rollback verified |

### Candidate Observation from Initial Code Inspection
- `scholarai/ingest/chunker.py` (`chunk_pages`, `_token_budget_chunks`, `_sliding_window`) is pure string/paragraph splitting and an obvious candidate to profile in Phase 0.
- `scholarai/rag/nodes/reranker.py` (`rerank`) is an LLM invocation via `get_llm("quick_qa")`, not a local cross-encoder; Rust will not speed up LLM inference there. Local retrieval/RRF logic in `scholarai/storage/vectors.py` should be profiled separately.

---

## 4. Boundary, Error Handling, and Configuration Design

### Python–Rust Boundary Rules
- Cross the boundary in **batches** (e.g. list of pages/documents), not per-paragraph or per-token.
- Release the Python GIL during pure-Rust CPU computation (`py.detach(...)` / `Python::allow_threads` per installed PyO3 version) when inputs are already copied or borrowed safely as Rust types.
- Avoid JSON serialization across the boundary when direct typed structs/tuples/lists work.

### Error Handling
- `scholar-core` and `scholar-text` define explicit error enums using `thiserror`.
- Production code paths forbid `unwrap()` and `expect()`.
- `scholar-python` translates Rust `Result<T, E>` into meaningful Python exceptions (`ValueError`, `RuntimeError`).

### Controlled Backend Selection
- Add an explicit backend selector in `scholarai/config.py` (e.g. `backend: Literal["python", "rust"] = "python"` on the relevant config model, configurable via `config/default.toml` or `config/local.toml`).
- Default remains `"python"` until Phase 5 promotion criteria pass.
- **No silent fallback:** If `"rust"` is explicitly selected and `scholar_rust` cannot be imported or fails to initialize, raise a clear `RuntimeError` immediately.

---

## 5. Testing and Verification Strategy

Every migrated unit requires all six layers:
1. **Rust unit tests** (`cargo test --workspace`) covering empty input, whitespace, Unicode/emoji, invalid configs, and boundary offsets.
2. **Binding integration tests** (`uv run pytest`) verifying `scholar_rust` import, type conversions, and exception mapping.
3. **Differential tests** comparing Python reference output and Rust output on identical deterministic fixtures (content, counts, order, offsets, metadata, errors).
4. **End-to-end tests** running existing `tests/` suite with backend set to `"python"` and `"rust"`.
5. **Release benchmarks** using Criterion (`cargo bench`) for Rust microbenchmarks and Python timing scripts using `uv run maturin develop --release` for boundary + end-to-end latency and peak memory.
6. **Static gates:** `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace`, `uv run pytest`.

---

## 6. Rollback Strategy

- Keep all Python reference implementations intact in `scholarai/`.
- Require zero SQLite or LanceDB schema changes for any Phase 0–2 migration.
- Roll back by setting the config backend back to `"python"` (or omitting `scholar_rust` when default is `"python"`).
- Preserve any failing differential or benchmark input as a permanent regression test.
