# Behavioral Contract: `scholarai/ingest/chunker.py`

**Role Prompt:** `.agents/migration_analysis.prompt.md`  
**Python Reference:** `scholarai/ingest/chunker.py` (`chunk_pages`, `_token_budget_chunks`, `_sliding_window`)  
**Caller:** `scholarai/ingest/pipeline.py:_ingest_file_inner`

## 1. Input Contract
- `pages: list[Page]` (fields: `page_number`, `title`, `heading`, `text`, `source_type="text"`, `image_url=""`, `bbox=None`, `original_payload=None`, `csv_path=None`).
- Config from `get_settings().chunking`:
  - `chunk_size: int` (default `800`, must be `> 0` in Rust `ChunkConfig`).
  - `chunk_overlap: int` (default `120`).

## 2. Exact Splitting Semantics
1. **Non-text pages (`source_type != "text"`):** Return `[page.text]` without splitting.
2. **Text pages (`source_type == "text"`):**
   - Split `text` on literal `"\n\n"`.
   - Trim each paragraph with Unicode whitespace stripping (`str.strip()`).
   - Skip empty paragraphs after stripping.
   - Measure paragraph length in **Unicode scalar values** (`len(para)` in Python, `para.chars().count()` in Rust), not UTF-8 bytes.
   - Accumulate paragraphs in `current` while `current_len + plen <= budget` (`current_len` is sum of `plen` without counting `"\n\n"` separators).
   - When `current_len + plen > budget`:
     - Flush `"\n\n".join(current)` if `current` is non-empty.
     - If `plen > budget`: split `para` using sliding window with `step = max(1, budget - overlap)` over character indices `0, step, 2*step, ...` taking `para[i : i + budget]`.
     - Else: start new `current = [para]` with `current_len = plen`.
   - Flush remaining `current` joined by `"\n\n"`.
3. **Output Metadata:** Global `chunk_index` `0..N-1` across all chunks of all pages.

## 3. Edge Cases
- Empty `pages` → `[]`.
- Empty or whitespace-only `page.text` (with `source_type == "text"`) → `[]` chunks for that page.
- Single word / short paragraph `<= budget` → 1 chunk.
- `overlap == 0` → `step == budget`.
- `overlap >= budget` → `step == 1`.
- `chunk_size == 0` → `ScholarError::InvalidConfig` (mapped to Python `ValueError`).
- Unicode / emoji / CJK / Devanagari → character indices, never split mid-codepoint.
