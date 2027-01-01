# Scholar-AI Rust Migration Rollback Strategy

## Principles
- Every migrated Rust kernel keeps its authoritative Python reference implementation intact.
- No SQLite or LanceDB schema changes are tied to backend selection.
- Switching back to Python requires a configuration change only.

## Rolling Back `chunk_pages`

### Option 1: Local Config Override (`config/local.toml`)
```toml
[chunking]
backend = "python"
```

### Option 2: Default Config (`config/default.toml` + `scholarai/config.py`)
1. Set `backend = "python"` in `config/default.toml` under `[chunking]`.
2. Set `backend: Literal["python", "rust"] = "python"` on `ChunkingConfig` in `scholarai/config.py`.

### Verification After Rollback
```bash
uv run pytest tests/test_chunker.py tests/differential/test_chunker_diff.py -v
```

## Rolling Back `detect_overlapping_document`

### Option 1: Local Config Override (`config/local.toml`)
```toml
[duplicate_detection]
backend = "python"
```

### Option 2: Default Config (`config/default.toml` + `scholarai/config.py`)
1. Set `backend = "python"` in `config/default.toml` under `[duplicate_detection]`.
2. Set `backend: Literal["python", "rust"] = "python"` on `DuplicateDetectionConfig` in `scholarai/config.py`.

### Verification After Rollback
```bash
uv run pytest tests/test_doc_relations.py tests/differential/test_overlap_diff.py -v
```
