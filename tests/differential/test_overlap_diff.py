"""Differential tests comparing Python and Rust overlap detection backends."""

from __future__ import annotations

from unittest.mock import patch

import lancedb
import pytest

from scholarai.config import get_settings
from scholarai.storage.vectors import detect_overlapping_document


def _run_overlap(
    queries: list[list[float]],
    *,
    backend: str,
    course: str | None = "bench",
    threshold: float = 0.30,
    exclude_doc_id: int | None = None,
) -> int | None:
    s = get_settings()
    orig = s.duplicate_detection.backend
    s.duplicate_detection.backend = backend  # type: ignore[assignment]
    try:
        return detect_overlapping_document(
            queries,
            [f"q_{i}" for i in range(len(queries))],
            [999] * len(queries),
            course=course,
            threshold=threshold,
            exclude_doc_id=exclude_doc_id,
        )
    finally:
        s.duplicate_detection.backend = orig


def test_overlap_python_rust_exact_parity(tmp_path) -> None:
    s = get_settings()
    orig_data_dir = s.paths.data_dir
    s.paths.data_dir = str(tmp_path)
    try:
        db = lancedb.connect(str(s.lancedb_path))
        rows = [
            {
                "id": "c1",
                "document_id": 10,
                "course": "bench",
                "title": "Doc10",
                "page": 1,
                "heading": "H",
                "chunk_index": 0,
                "text": "a",
                "source_type": "text",
                "image_url": "",
                "original_payload": None,
                "csv_path": None,
                "vector": [1.0, 0.0, 0.0, 0.0],
            },
            {
                "id": "c2",
                "document_id": 20,
                "course": "bench",
                "title": "Doc20",
                "page": 1,
                "heading": "H",
                "chunk_index": 0,
                "text": "b",
                "source_type": "text",
                "image_url": "",
                "original_payload": None,
                "csv_path": None,
                "vector": [0.0, 1.0, 0.0, 0.0],
            },
        ]
        db.create_table("chunks", data=rows)

        queries = [
            [0.95, 0.05, 0.0, 0.0],
            [0.90, 0.10, 0.0, 0.0],
            [0.05, 0.95, 0.0, 0.0],
        ]
        assert _run_overlap(queries, backend="python") == _run_overlap(queries, backend="rust") == 10
        assert (
            _run_overlap(queries, backend="python", exclude_doc_id=10)
            == _run_overlap(queries, backend="rust", exclude_doc_id=10)
            == 20
        )
        assert (
            _run_overlap(queries, backend="python", threshold=0.9)
            == _run_overlap(queries, backend="rust", threshold=0.9)
            is None
        )
        assert _run_overlap([], backend="python") == _run_overlap([], backend="rust") is None
    finally:
        s.paths.data_dir = orig_data_dir


def test_overlap_rust_fails_visibly_when_missing() -> None:
    s = get_settings()
    orig = s.duplicate_detection.backend
    s.duplicate_detection.backend = "rust"
    try:
        with (
            patch("scholarai.storage.vectors._has_table", return_value=True),
            patch("scholarai.storage.vectors._open_table", return_value=object()),
            patch("importlib.import_module", side_effect=ImportError("missing")),
        ):
            with pytest.raises(RuntimeError, match="scholar_rust"):
                detect_overlapping_document([[1.0, 0.0]], ["q"], [1], course="bench")
    finally:
        s.duplicate_detection.backend = orig
