# Agent 2: DB & Storage Fixes (SQLite + LanceDB)

## Goal
Fix LanceDB `list_tables()` bugs, SQLite foreign keys and concurrency pragmas, soft-delete/cascade bugs, missing indexes, and N+1 queries.

## Owned Files
- `scholarai/storage/__init__.py`
- `scholarai/storage/models.py`
- `scholarai/storage/vectors.py`
- `scholarai/api/activity_service.py`
- `scholarai/api/knowledge_service.py`
- `scholarai/api/export_service.py`

---

## Errors & Exact Fixes

### 1. LanceDB `list_tables()` membership bug & `table_names()` deprecation
- **Where**: `scholarai/storage/vectors.py:53,334,391`
- **Root cause**:
  - In LanceDB `0.33.0`, `db.list_tables()` returns `ListTablesResponse(tables=[...], page_token=None)`, not `list[str]`. `NOTEB_TABLE_NAME in db.list_tables()` at `:334` and `:391` always evaluates `False`. `_noteb_table()` always returns `None` and `add_notebook_chunks` always calls `create_table()`, failing with `TableAlreadyExistsError` after the first notebook.
  - Line `53` uses deprecated `_db().table_names()`.
- **Fix**:
  1. Add a small helper `_table_names(db) -> list[str]` returning `list(db.list_tables().tables)` (or `getattr(res, "tables", res)`).
  2. Use `_table_names(_db())` at `:53`, `:334`, and `:391`.

### 2. `hybrid_search` return type mismatch & missing `prefilter=True`
- **Where**: `scholarai/storage/vectors.py:265-266,291`
- **Root cause**:
  - When `not _has_table()` and `return_count=True`, `:266` returns `[]` instead of `([], 0)`.
  - Line `291` `fq.where(where_clause)` lacks `prefilter=True` (unlike `:178,281`).
- **Fix**:
  1. At `:265-266`: `return ([], 0) if return_count else []`.
  2. At `:291`: `fq = fq.where(where_clause, prefilter=True)`.

### 3. SQLite `PRAGMA foreign_keys=ON`, `WAL`, `busy_timeout`, and thread safety
- **Where**: `scholarai/storage/__init__.py:19-34,168-230`
- **Root cause**:
  - No `PRAGMA foreign_keys=ON`, so `ForeignKey("notebooks.id", ondelete="SET NULL")` (`models.py:577`) is ignored.
  - No `WAL` or `busy_timeout`, and no lock around lazy `_engine` / `_session_factory` initialization.
  - `_ensure_columns()` omits `whiteboards` columns (`concept_id`, `source`, `status`, `updated_at`) and does not create indexes for newly added indexed columns.
  - `get_db()` at `:34` is unused dead code.
- **Fix**:
  1. Register a `@event.listens_for(_engine, "connect")` listener executing `PRAGMA foreign_keys=ON`, `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`.
  2. Guard `_engine` and `_session_factory` initialization with `threading.Lock()`.
  3. Add missing `whiteboards` columns to `_ADDED_COLUMNS` and create missing indexes in `_ensure_columns()` for columns marked `index=True`.
  4. Remove unused `get_db()` at `:34-39` (verify no callers with `rg get_db` first).

### 4. `get_course()` soft-delete bypass & `_cascade_delete_chat_messages()` LIKE bug
- **Where**: `scholarai/storage/models.py:69-75,799-811`
- **Root cause**:
  - `get_course()` queries `Course` without `Course.is_deleted == False` and loads all courses into Python on fallback.
  - `_cascade_delete_chat_messages()` uses `sources LIKE '%"1"%'` which false-matches text, misses integer `"document_id": 1`, and fails to escape `%`/`_` in `target.title`.
- **Fix**:
  1. Filter `Course.is_deleted == False` in `get_course()` and use SQL `func.lower(Course.name) == name.lower()` instead of loading all rows.
  2. In `_cascade_delete_chat_messages()`, parse `msg.sources` JSON safely in Python (or match exact `document_id` / `title` keys) when filtering candidate rows, escaping `%` and `_` in `LIKE` pre-filters.

### 5. Missing `course` indexes, N+1 queries, and cache/timestamp bugs
- **Where**:
  - `scholarai/storage/models.py`: 17 `course` columns (`decks`, `quizzes`, `notebooks`, `diagrams`, `mindmaps`, `whiteboards`, `difference_tables`, `revisions`, `concepts`, `dep_concepts`, `question_papers`, `pyq_questions`, `topic_stats`, `learning_packages`, `learning_paths`, `exam_sessions`, `chat_sessions`), `get_cached_embedding` (`:764-770`), `set_cached_embedding` (`:779-794`), `ProviderConfig` (`:834-835`), `UsageRecord` (`:850`).
  - `scholarai/api/activity_service.py:124-128`, `knowledge_service.py:228-234`, `export_service.py:333-335`.
  - `scholarai/storage/vectors.py:472-484` (`detect_overlapping_document`).
- **Fix**:
  1. Add `index=True` on the 17 `course` columns (and ensure `_ensure_columns()` creates `CREATE INDEX IF NOT EXISTS` for existing DBs).
  2. Replace `datetime.utcnow` with `lambda: datetime.now(timezone.utc)` in `ProviderConfig`/`UsageRecord` and `get_cached_embedding`; remove commit-on-read in `get_cached_embedding`; handle `IntegrityError` in `set_cached_embedding` and use bulk `DELETE` instead of Python loop.
  3. Add `options(selectinload(Deck.cards))` in `activity_service.py`, `knowledge_service.py`, and `export_service.py`.
  4. Log exceptions in `vectors.py` instead of bare `except Exception: pass` / silent returns.

---

## Verification
```bash
uv run pytest tests/test_lancedb.py tests/test_doc_relations.py tests/test_missing_features.py tests/test_auto_save.py -v
```
Also verify `add_notebook_chunks` called twice for two different notebooks succeeds without `TableAlreadyExistsError`, and `search_notebook_chunks` returns results.
