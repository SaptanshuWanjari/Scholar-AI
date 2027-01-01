# Scholar-AI Performance Baselines (Phase 0)

**Date:** 2027-01-01  
**Commit:** `bcda43a` (branch `migration/phase-0-baseline`)  
**Script:** `scripts/bench_baseline.py`  
**Role Prompt:** `.agents/performance_investigation.prompt.md`

## Environment

- **OS & Kernel:** Linux `7.3.11-arch1-2` (`x86_64`)
- **CPU:** 13th Gen Intel(R) Core(TM) i7-13620H (16 logical CPUs)
- **RAM:** 15 GiB total (~5.6 GiB available)
- **Python:** `3.12.13` (`uv` environment)
- **Rust:** `rustc 1.101.0` (not invoked in Phase 0)

## Dataset & SHA-256 Checksums (`tests/fixtures/bench/`)

Synthetic dataset totaling 599,919 bytes (no private study material):

| File | Bytes | Chunks (`chunk_pages`) | SHA-256 |
|---|---|---|---|
| `small_note.md` | 1,448 | 8 | `b34287c2a4a912c797cf48efdb8fbdeb80e3ce3de55d7b2cc4515723dab93dde` |
| `medium_lecture.md` | 55,191 | 69 | `96bc9f9054d8d1ba6a12a5f3bcec1db8cb37df97be15f42a8fc1eca9cd1d7a56` |
| `large_corpus.txt` | 516,340 | 880 | `3afd19ada07e9f11b6b475443f706511bafb691b9e70da89a1680f88d309a117` |
| `unicode_mixed.md` | 26,940 | 18 | `302298ce40c63b83da595bff921903fb24520d75cbec7c570da48a1645923ad0` |

## Measured Results (2 Independent Runs)

Ollama inference was **excluded** so pure Python CPU and LanceDB disk/vector operations are isolated.

| Operation | Warmup / Iters | Run 1 Median (ms) | Run 2 Median (ms) | Run 1 P95 (ms) | Run 2 P95 (ms) | Peak Traced Mem (KB) | Dominant Cost |
|---|---:|---:|---:|---:|---:|---:|---|
| `sha256_all_fixtures` | 3 / 20 | 0.3179 | 0.3087 | 0.3698 | 0.4774 | 509.29 | C-backed OpenSSL/hashlib |
| `load_markdown:small_note.md` | 3 / 15 | 0.0498 | 0.0507 | 0.0571 | 0.0581 | 8.78 | File read + str ops |
| `load_markdown:medium_lecture.md` | 3 / 15 | 0.2581 | 0.2551 | 0.2822 | 0.5145 | 225.95 | File read + str ops |
| `load_markdown:unicode_mixed.md` | 3 / 15 | 0.2940 | 0.2941 | 0.3489 | 0.3355 | 232.92 | File read + UTF-8 decode |
| `load_markdown:large_corpus.txt` | 3 / 15 | 0.6464 | 0.6289 | 0.7280 | 0.7164 | 2042.44 | File read + str ops |
| `load_pdf:sample.pdf` (3.6 KB) | 2 / 10 | 86.6409 | 86.8915 | 106.8297 | 88.4006 | 1251.63 | PyMuPDF C layout/tables |
| `chunk_pages:small_note.md` | 3 / 20 | 0.0236 | 0.0249 | 0.0275 | 0.0307 | 3.07 | Pure Python string split |
| `chunk_pages:unicode_mixed.md` | 3 / 20 | 0.2239 | 0.2273 | 0.2353 | 0.2431 | 109.53 | Pure Python string split |
| `chunk_pages:medium_lecture.md` | 3 / 20 | 0.3204 | 0.3341 | 0.3446 | 0.3525 | 119.60 | Pure Python string split |
| `chunk_pages:large_corpus.txt` | 3 / 20 | 3.5248 | 3.5912 | 3.8066 | 3.8409 | 1127.01 | Pure Python string split |
| `split_sentences:medium_lecture.md` | 3 / 15 | 0.6391 | 0.6557 | 0.6732 | 0.6944 | 128.60 | Python regex (`re`) |
| `split_sentences:large_corpus.txt` | 2 / 10 | 5.5331 | 5.6291 | 6.1253 | 5.8551 | 1134.97 | Python regex (`re`) |
| `parse_scores:json` | 5 / 50 | 0.0076 | 0.0075 | 0.0080 | 0.0078 | 1.75 | C-backed `json` + `re` |
| `rrf_fuse:200x200` | 5 / 50 | 0.1335 | 0.1326 | 0.1372 | 0.1585 | 22.44 | Python dict/sort |
| `lancedb_create_table:medium` (69 chunks) | 0 / 1 | 4.6012 | 4.0777 | — | — | — | LanceDB disk/Arrow |
| `lancedb_vector_search:medium` (64-d) | 2 / 15 | 2.3414 | 2.2189 | 3.0044 | 2.8937 | 107.09 | LanceDB ANN/disk |

## Analysis & Phase 0 Exit Gate Recommendation

1. **Run-to-run variance:** Median timings across both runs agree within ~1–5%.
2. **Pure-CPU Python kernels are currently sub-4 ms on 516 KB documents:**
   - `chunk_pages` processes 516 KB (`880` chunks) in **3.52–3.59 ms** and a 55 KB lecture (`69` chunks) in **0.32–0.33 ms**.
   - `rrf_fuse:200x200` takes **0.13 ms**; `parse_scores:json` takes **0.0075 ms**.
   - `_split_into_sentences` takes **5.53–5.63 ms** on 516 KB, but in production (`verifier.py`) it only runs on short LLM responses (<4 KB).
3. **Dominant non-LLM cost observed:** `load_pdf` on a tiny 3.6 KB PDF took **86.6–86.9 ms** (24× slower than chunking 516 KB of text), driven by PyMuPDF layout/table/drawing analysis.
4. **Recommendation (`INVESTIGATE FURTHER` / Gate Decision):**
   - Pure-Python `chunk_pages` is the cleanest **Phase 2** candidate if the goal is establishing the PyO3 pipeline or accelerating multi-hundred-MB bulk re-indexing / future exact tokenization.
   - However, for typical single-document ingestion, **PyMuPDF (`load_pdf`) and Ollama inference dominate latency**, so moving `chunk_pages` to Rust will not produce a large user-visible speedup on single lectures.
   - **Human decision requested:** Proceed to Phase 1 (`migration/rust-workspace`) + Phase 2 (`chunk_pages`) as planned, OR profile a real multi-page vector-heavy PDF first before writing Rust.

---

## Phase 2 Benchmarks: `chunk_pages` (`python` vs `rust` in Release Mode)

**Commit:** `bd61119` (+ Phase 2 changes on `migration/chunking`)  
**Script:** `scripts/bench_chunker.py` (`warmup=3`, `iters=25`) and `cargo bench -p scholar-text --bench chunker`

### Criterion Microbenchmark (Pure Rust)
- `chunk_text_medium` (300 paragraphs): **[19.557 µs, 19.643 µs, 19.740 µs]** (100 samples, 3s warmup).

### Integrated `chunk_pages` Comparison (Including PyO3 Boundary + Python Dicts)

Latency measured without `tracemalloc` hook overhead; peak Python traced memory measured in a separate pass.

| Fixture | Chunks | Python Median (ms) | Rust Median (ms) | Speedup | Python Peak Traced (KB) | Rust Peak Traced (KB) |
|---|---:|---:|---:|---:|---:|---:|
| `small_note.md` | 8 | 0.0048 | 0.0056 | 0.86× | 2.91 | 3.99 |
| `medium_lecture.md` | 69 | 0.0660 | 0.0343 | **1.92×** | 119.44 | 71.26 |
| `unicode_mixed.md` | 18 | 0.0347 | 0.0328 | 1.06× | 109.37 | 63.00 |
| `large_corpus.txt` | 880 | 0.6586 | 0.3421 | **1.93×** | 1121.85 | 850.09 |

### Phase 2 Benchmark Verdict: `ACCEPT` (Promoted in Phase 5)
- Meets the ≥20% improvement gate on `medium_lecture.md` (+92%) and `large_corpus.txt` (+93%), with lower Python traced memory.
- On tiny/short inputs (`small_note.md` 8 chunks, `unicode_mixed.md` 18 chunks), PyO3 call/conversion overhead dominates (~5–33 µs).
- Boundary dict construction in Python dominates the remaining 0.34 ms on 880 chunks.

### End-to-End `ingest_file` Impact (`large_corpus.txt`, 880 Chunks, Dummy Embeddings)
- `python` backend median: **17.434 ms** (5 runs, SQLite + LanceDB, no Ollama).
- `rust` backend median: **16.347 ms** (5 runs, SQLite + LanceDB, no Ollama).
- SQLite + LanceDB table writes dominate non-LLM ingestion; real Ollama embeddings dominate production ingestion.
- **T1.3 Bulk `chunk_texts_batch` Gate (`100 × medium_lecture.md`, 5.5 MB):** **2.33 ms** single-threaded (<5 ms threshold → `REJECT` adding `rayon` to `scholar-text`).

---

## Phase 6 Re-Profiling Verdict: `STOP` (No Further Migration Justified)

- `loaders.py` diagram bbox-merge loop (`while changed:`) on 500 synthetic `fitz.Rect` boxes: **3.45 ms** (`fitz.Rect` is C-backed).
- `scripts/bench_pdf_dense.py` (`dense_10p.pdf`, 10 pages, 80 rects/page, OCR/vision/tables off): **609.387 ms** median (`625.823 ms` P95), dominated by PyMuPDF C extraction/rendering.
- `scripts/bench_overlap.py` (`detect_overlapping_document`, 100 query chunks vs 500 store chunks):
  - Initial (`f5f7522`): `python` **157.135 ms** median (`197.304 ms` P95) vs `rust` **13.193 ms** median (`13.970 ms` P95) — **11.91× speedup**.
  - Post-review (`f64` dot/norm + deterministic tie-break + single-pass Python extraction): `python` **161.014 ms** median (`165.234 ms` P95, `144.63 KB` peak traced) vs `rust` **10.408 ms** median (`10.749 ms` P95, `1115.22 KB` peak traced) — **15.47× speedup** (`ACCEPT`).
  - Arrow + flat `PyBuffer` + `rayon` (`detect_overlapping_doc_flat` on `main`): `python` **158.533 ms** median (`162.849 ms` P95, `142.93 KB` peak traced) vs `rust` **3.135 ms** median (`4.406 ms` P95, **`35.29 KB`** peak traced) — **50.57× speedup** and **31.6× lower Python traced memory**.
  - Large-corpus `200×2000` (64-d) `detect_overlapping_doc_flat`: sequential `14.18 ms` → `rayon` parallel **`5.302 ms`** (**2.67× speedup**).
- End-to-End `ingest_file` Impact with `duplicate_detection.enabled = True` (500-chunk pre-seeded course, dummy 64-d embeddings, `chunking.backend = "rust"`, `metadata_extraction = False`, no Ollama):
  - `medium_lecture.md` (69 chunks): `python` **126.026 ms** median (`139.197 ms` P95) → `rust` **17.483 ms** median (`21.379 ms` P95) — **7.21× speedup**.
  - `large_corpus.txt` (880 chunks): `python` **1454.992 ms** median (`1587.369 ms` P95) → `rust` **24.885 ms** median (`28.793 ms` P95) — **58.47× speedup**.
- `vectors.py` `hybrid_search` RRF (`200x200`): **0.1335 ms** (Phase 0).
- No remaining pure-Python CPU kernel justifies PyO3 boundary/maintenance cost at this time; `detect_overlapping_document` should be addressed via Python/LanceDB batching if needed.

