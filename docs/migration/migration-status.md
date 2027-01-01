# Scholar-AI Rust Migration Status

| Phase | Branch | Status | Evidence | Notes |
|---|---|---|---|---|
| **Planning** | `migration/planning` | Completed | `05ae425`, `bcda43a` | Design spec + Phase 0-2 plans committed |
| **Phase 0: Map & Baseline** | `migration/phase-0-baseline` | Completed (Awaiting Gate Sign-off) | `docs/migration/repository-map.md`, `docs/migration/performance-baselines.md`, `scripts/bench_baseline.py`, `uv run pytest -q` (130 passed, 22 skipped) | Pure-CPU `chunk_pages` is 3.52–3.59 ms on 516 KB; `load_pdf` (86.6 ms on 3.6 KB PDF) & Ollama dominate single-doc latency |
| **Phase 1: Rust Scaffold** | `migration/rust-workspace` | Completed | `rust/Cargo.toml`, `scholar-core`, `scholar-text`, `scholar-python`, `tests/test_rust_scaffold.py`, `ADR-001`, `ADR-002` | `scholar_rust` builds in release mode into `.venv` and passes `pytest` |
| **Phase 2: First Kernel** | `migration/chunking` | Completed & Promoted (Default `"rust"`) | `scholar_text::chunk_text`, `scholar_rust.chunk_texts_batch`, `tests/differential/test_chunker_diff.py`, Criterion + `scripts/bench_chunker.py` | 1.92×–1.93× speedup on medium/large fixtures; E2E `ingest_file` 17.43 ms → 16.35 ms; rollback documented in `docs/migration/rollback-strategy.md` |
| **Phase 6: Re-profile & CI** | `migration/chunking` | Completed | `.github/workflows/ci.yml`, `scripts/bench_pdf_dense.py` (609.4 ms) | PyMuPDF C calls dominate dense PDFs; no PDF Rust kernel justified |
| **Phase 7: Overlap Batching** | `migration/overlap-batching` | Completed & Promoted (Default `"rust"`) | `scholar-retrieval`, `scholar_rust.detect_overlapping_doc`, `tests/differential/test_overlap_diff.py`, `scripts/bench_overlap.py` | **15.47×** kernel speedup (`161.01 ms` → `10.41 ms` on 100×500); E2E `ingest_file` **5.39×** (`medium_lecture.md`, `125.12 ms` → `23.20 ms`) / **33.89×** (`large_corpus.txt`, `1440.82 ms` → `42.51 ms`); rollback documented in `docs/migration/rollback-strategy.md` |
