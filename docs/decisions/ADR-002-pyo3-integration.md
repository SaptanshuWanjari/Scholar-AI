# ADR-002: PyO3 and Maturin Integration Boundary

## Status
Accepted

## Context
`scholarai/` lives at the repository root and is packaged via `hatchling.build` in `pyproject.toml`. Introducing Rust requires a predictable build and import path in the `uv` virtual environment without breaking existing Python tooling or `./start.sh`.

## Decision
1. Keep root `pyproject.toml` on `hatchling.build`.
2. Build a separate local extension module `scholar_rust` from `rust/crates/scholar-python/` using `maturin` (`uv run maturin develop -m rust/crates/scholar-python/Cargo.toml`).
3. Keep `scholar-core` and `scholar-text` free of `pyo3` so `cargo test --workspace` and `cargo bench` run standalone.
4. Translate Rust `thiserror` errors into Python `ValueError` or `RuntimeError` at the `scholar-python` boundary, and release the Python GIL during pure-Rust batch CPU work when safe.
5. Never silently fall back to Python when the user explicitly selects `"rust"` in configuration; fail loudly if `scholar_rust` cannot be imported.

## Alternatives considered
1. **Switch root `pyproject.toml` `build-backend` to `maturin`:** Rejected for Phase 1 to avoid coupling pure-Python development and packaging to Rust toolchain availability.

## Consequences
- Developers without Rust can continue running `scholarai` on the Python backend.
- Developers building Rust kernels run `uv run maturin develop` (or `--release` for benchmarks) to install `scholar_rust` into `.venv`.

## Validation
- `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings`, and `cargo test --workspace` pass.
- `uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml` installs `scholar_rust` into `.venv` and `uv run pytest` passes.
