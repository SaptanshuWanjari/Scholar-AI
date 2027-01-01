# Phase 1 Implementation Plan: Rust Workspace and PyO3 Scaffold

Source spec: [2027-01-01-rust-migration-design.md](file:///home/saptanshu/MyFiles/Projects/study-cli/docs/superpowers/specs/2027-01-01-rust-migration-design.md)  
Branch: `migration/rust-workspace` (branch from `main` after Phase 0)  
Prerequisite: Phase 0 exit gate passed

## Overview

Establish an isolated Cargo workspace under `rust/` and a thin PyO3 + maturin extension (`scholar_rust`) that builds into the project `uv` environment while keeping root `pyproject.toml` on `hatchling.build`.

## Unit Order and Dependency Graph

```text
[P1-1: ADRs 001 & 002] ──▶ [P1-2: Cargo Workspace + Core/Text Crates] ──▶ [P1-3: PyO3 Crate + Maturin Build] ──▶ [P1-4: Python Smoke Integration Test]
```

- Sequential chain: each unit verifies the build/test layer before adding the Python boundary.

### Files Touched
- `docs/decisions/ADR-001-hybrid-architecture.md` (`P1-1`)
- `docs/decisions/ADR-002-pyo3-integration.md` (`P1-1`)
- `rust/Cargo.toml`, `rust/crates/scholar-core/*`, `rust/crates/scholar-text/*` (`P1-2`)
- `rust/crates/scholar-python/*` (`P1-3`)
- `pyproject.toml` (only if adding `maturin` to `[dependency-groups] dev`) (`P1-3`)
- `tests/test_rust_scaffold.py` (`P1-4`)
- `docs/migration/migration-status.md` (`P1-4`)

---

## Task P1-1: Record Architecture Decision Records

**Dependencies:** Phase 0 exit gate  
**Files touched:** `docs/decisions/ADR-001-hybrid-architecture.md`, `docs/decisions/ADR-002-pyo3-integration.md`

**Acceptance criteria:**
- [ ] `ADR-001` documents Python orchestration + Rust CPU-kernel split and non-goals (no Axum, no LanceDB replacement, no full rewrite).
- [ ] `ADR-002` documents separate `scholar_rust` PyO3/maturin extension vs changing root `hatchling` build backend, error translation, and GIL release policy.

**Verification:**
- [ ] Manual check: ADRs follow guide Section 10 template (Status, Context, Decision, Alternatives, Consequences, Validation).

---

## Task P1-2: Create Cargo Workspace (`scholar-core`, `scholar-text`)

**Dependencies:** `P1-1`  
**Files touched:** `rust/Cargo.toml`, `rust/crates/scholar-core/Cargo.toml`, `rust/crates/scholar-core/src/lib.rs`, `rust/crates/scholar-text/Cargo.toml`, `rust/crates/scholar-text/src/lib.rs`

**Acceptance criteria:**
- [ ] Workspace uses `resolver = "2"` and stable Rust (`1.101.0` verified on host).
- [ ] `scholar-core` defines shared error type with `thiserror` and zero `pyo3` dependencies.
- [ ] `scholar-text` exports a trivial smoke function (e.g. `ping() -> &'static str`) with a Rust unit test.
- [ ] No `unwrap()` or `expect()` in library code.

**Verification:**
- [ ] Unit: `cargo test --workspace` passes.
- [ ] Build: `cargo fmt --all -- --check && cargo clippy --workspace --all-targets -- -D warnings` passes.

---

## Task P1-3: Add `scholar-python` PyO3 Crate and Maturin Config

**Dependencies:** `P1-2`  
**Files touched:** `rust/Cargo.toml`, `rust/crates/scholar-python/Cargo.toml`, `rust/crates/scholar-python/pyproject.toml`, `rust/crates/scholar-python/src/lib.rs`, `pyproject.toml` (dev dependency `maturin` if absent)

**Acceptance criteria:**
- [ ] `scholar-python` depends on `scholar-core`, `scholar-text`, and `pyo3` (`extension-module` feature).
- [ ] `#[pymodule] fn scholar_rust(...)` exposes minimal smoke function delegating to `scholar_text`.
- [ ] Root `pyproject.toml` keeps `build-backend = "hatchling.build"`.

**Verification:**
- [ ] Build: `uv run maturin develop -m rust/crates/scholar-python/Cargo.toml` succeeds.
- [ ] Live: `uv run python -c "import scholar_rust; print(scholar_rust.__file__)"` imports from `.venv`.

---

## Task P1-4: Add Python Integration Smoke Test and Release Build Check

**Dependencies:** `P1-3`  
**Files touched:** `tests/test_rust_scaffold.py`, `docs/migration/migration-status.md`

**Acceptance criteria:**
- [ ] `tests/test_rust_scaffold.py` verifies `scholar_rust` import and smoke call.
- [ ] Release build (`uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml`) succeeds and passes `pytest`.
- [ ] `docs/migration/migration-status.md` marks Phase 1 complete.

**Verification:**
- [ ] Unit: `cargo test --workspace && uv run pytest` passes all tests.
- [ ] Perf/Build: `maturin develop --release` builds cleanly with zero warnings.
