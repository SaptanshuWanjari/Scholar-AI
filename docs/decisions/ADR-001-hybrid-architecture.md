# ADR-001: Hybrid Python-Rust Architecture

## Status
Accepted

## Context
Scholar-AI is a Python 3.12 application using FastAPI, Typer, LangGraph, LangChain, SQLAlchemy/SQLite, LanceDB, and Ollama/cloud LLM providers (`scholarai/`). Phase 0 baselines (`docs/migration/performance-baselines.md`) showed that model inference and PyMuPDF PDF layout extraction dominate single-document latency, while pure-Python CPU kernels (such as `chunk_pages` at ~3.5 ms per 516 KB) are candidates for incremental acceleration on bulk workloads.

## Decision
Keep Python (`scholarai/`) as the authoritative orchestration, API, CLI, persistence, and LLM-client layer. Introduce Rust incrementally only for well-defined, pure CPU-bound kernels in isolated crates under `rust/crates/`, keeping domain logic free of PyO3 dependencies (`scholar-core`, `scholar-text`).

## Alternatives considered
1. **Full backend rewrite in Rust (e.g. Axum + custom RAG):** Rejected. High risk, duplicates LangGraph/SQLAlchemy/LanceDB ecosystems, and does not accelerate LLM inference.
2. **Pure Python + Cython/Numba:** Rejected. Less ergonomic memory safety and tooling than Cargo + PyO3 for structured text and batch kernels.

## Consequences
- Existing FastAPI/Typer/LangGraph/SQLite/LanceDB contracts remain unchanged.
- Every Rust kernel keeps its Python reference implementation and an explicit config switch defaulting to Python until verified.

## Validation
- Existing `uv run pytest` suite (130 passed, 22 skipped) continues passing with zero regressions.
- Future migrated kernels must pass differential tests and release benchmarks (≥20% speedup on targeted op).
