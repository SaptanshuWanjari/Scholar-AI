# Phase 2 Implementation Plan: First Pure-CPU Kernel Migration Template

Source spec: [2027-01-01-rust-migration-design.md](file:///home/saptanshu/MyFiles/Projects/study-cli/docs/superpowers/specs/2027-01-01-rust-migration-design.md)  
Branch: `migration/<kernel-name>` (e.g. `migration/chunking` or `migration/text-normalization`, branched after Phase 1)  
Prerequisites: Phase 0 bottleneck evidence + Phase 1 scaffold passing  
Prompts used: `.agents/migration_analysis.prompt.md`, `.agents/rust_implementation.prompt.md`, `.agents/rust_reviewer.prompt.md`, `.agents/performance_investigation.prompt.md`

## Overview

Migrate one single, pure, CPU-bound operation identified in Phase 0 (most likely `scholarai/ingest/chunker.py` or text normalization) behind an explicit config flag in `scholarai/config.py`, keeping Python as the default reference implementation until differential tests and release benchmarks pass.

## Unit Order and Dependency Graph

```text
[P2-1: Behavioral Contract & Spec] ──▶ [P2-2: Rust Kernel + Unit/Prop Tests] ──▶ [P2-3: Thin PyO3 Batch Binding]
                                                                                          │
[P2-6: Independent Review & Rollback Gate] ◀── [P2-5: Release Benchmarks] ◀── [P2-4: Config Switch + Differential Tests]
```

### Files Touched
- `docs/migration/<kernel>-contract.md` (`P2-1`)
- `rust/crates/scholar-text/src/*` (`P2-2`)
- `rust/crates/scholar-python/src/*` (`P2-3`)
- `scholarai/config.py`, target `scholarai/` module adapter (`P2-4`)
- `tests/differential/test_<kernel>_diff.py` (`P2-4`)
- `rust/crates/scholar-text/benches/*`, `scripts/bench_<kernel>.py`, `docs/migration/performance-baselines.md` (`P2-5`)
- `docs/migration/migration-status.md` (`P2-6`)

---

## Task P2-1: Document Behavioral Contract and Edge Cases

**Dependencies:** Phase 0 + Phase 1 complete  
**Files touched:** `docs/migration/<kernel>-contract.md`  
**Role prompt:** `.agents/migration_analysis.prompt.md`

**Acceptance criteria:**
- [ ] Document exact input/output types, ordering, defaults, error conditions, Unicode/offset semantics, empty-input behavior, and determinism.
- [ ] Confirm Python reference tests cover all edge cases in `tests/` before writing Rust.

**Verification:**
- [ ] Unit: Existing Python tests for target module pass (`uv run pytest tests/test_<module>.py`).

---

## Task P2-2: Implement Pure Rust Kernel and Unit/Property Tests

**Dependencies:** `P2-1`  
**Files touched:** `rust/crates/scholar-text/src/<kernel>.rs`, `rust/crates/scholar-text/Cargo.toml`  
**Role prompt:** `.agents/rust_implementation.prompt.md`

**Acceptance criteria:**
- [ ] Zero PyO3 imports in `scholar-text`.
- [ ] Explicit `thiserror` error types; no `unwrap()`/`expect()` on production paths.
- [ ] Unit tests cover empty input, whitespace-only, Unicode/emoji, non-Latin scripts, long tokens, and invalid configs.
- [ ] Property tests (`proptest`) verify invariants (order, coverage, boundaries).

**Verification:**
- [ ] Unit: `cargo test --workspace` passes.
- [ ] Static: `cargo fmt --all -- --check && cargo clippy --workspace --all-targets -- -D warnings` passes.

---

## Task P2-3: Expose Thin Batch-Oriented PyO3 Binding

**Dependencies:** `P2-2`  
**Files touched:** `rust/crates/scholar-python/src/lib.rs`

**Acceptance criteria:**
- [ ] Batch API accepts list/sequence of inputs in one boundary call (not per-item).
- [ ] Releases GIL during pure-Rust CPU computation when safe.
- [ ] Translates Rust errors to explicit Python exceptions (`ValueError` / `RuntimeError`).

**Verification:**
- [ ] Build: `uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml` succeeds.
- [ ] Live: Python smoke call converts inputs, runs Rust kernel, and maps invalid-config errors to Python exceptions.

---

## Task P2-4: Wire Config Switch and Differential Tests

**Dependencies:** `P2-3`  
**Files touched:** `scholarai/config.py`, target `scholarai/` module, `tests/differential/test_<kernel>_diff.py`

**Acceptance criteria:**
- [ ] Add `backend: Literal["python", "rust"] = "python"` to relevant config class in `scholarai/config.py`.
- [ ] Default remains `"python"`.
- [ ] Selecting `"rust"` when `scholar_rust` is unavailable raises `RuntimeError` visibly (no silent fallback).
- [ ] Differential test suite runs identical inputs through both `"python"` and `"rust"` backends and asserts exact parity.

**Verification:**
- [ ] Unit: `uv run pytest` passes full suite (including differential tests).
- [ ] Live: Manually test missing-extension failure when `"rust"` is forced without `scholar_rust` installed.

---

## Task P2-5: Run Release Microbenchmarks and End-to-End Benchmarks

**Dependencies:** `P2-4`  
**Files touched:** `rust/crates/scholar-text/benches/<kernel>.rs`, `scripts/bench_<kernel>.py`, `docs/migration/performance-baselines.md`  
**Role prompt:** `.agents/performance_investigation.prompt.md`

**Acceptance criteria:**
- [ ] Criterion microbenchmark (`cargo bench`) measures pure Rust kernel in release mode.
- [ ] Python benchmark measures `maturin develop --release` boundary overhead + end-to-end workflow on Phase 0 dataset.
- [ ] Record CPU, RAM, commit hash, compiler/Python versions, median/P95 latency, and peak memory.
- [ ] Gate check: ≥20% repeatable improvement on targeted op with no unexplained memory regression.

**Verification:**
- [ ] Perf: Benchmark report appended to `docs/migration/performance-baselines.md` with `ACCEPT` / `REJECT` / `INVESTIGATE FURTHER` recommendation.

---

## Task P2-6: Independent Rust Review and Rollback Verification

**Dependencies:** `P2-5`  
**Files touched:** `docs/migration/migration-status.md`  
**Role prompt:** `.agents/rust_reviewer.prompt.md`

**Acceptance criteria:**
- [ ] Independent review checks behavioral equivalence, ownership/borrowing, allocations, panic paths, GIL handling, and privacy.
- [ ] Rollback verified by switching config back to `"python"` and running `uv run pytest`.
- [ ] Promotion to default `"rust"` occurs only in a separate decision after review sign-off.

**Verification:**
- [ ] Unit & E2E: `cargo fmt --all -- --check && cargo clippy --workspace --all-targets -- -D warnings && cargo test --workspace && uv run pytest` all pass.
