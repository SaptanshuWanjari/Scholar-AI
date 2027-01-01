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


def _seed_table(tmp_path, rows: list[dict]) -> None:
    s = get_settings()
    s.paths.data_dir = str(tmp_path)
    db = lancedb.connect(str(s.lancedb_path))
    db.create_table("chunks", data=rows)


def _row(cid: str, doc_id: int, course: str, vec: list[float]) -> dict:
    return {
        "id": cid,
        "document_id": doc_id,
        "course": course,
        "title": f"Doc{doc_id}",
        "page": 1,
        "heading": "H",
        "chunk_index": 0,
        "text": cid,
        "source_type": "text",
        "image_url": "",
        "original_payload": None,
        "csv_path": None,
        "vector": vec,
    }


def test_overlap_python_rust_exact_parity(tmp_path) -> None:
    s = get_settings()
    orig_data_dir = s.paths.data_dir
    try:
        rows = [
            _row("c1", 10, "bench", [1.0, 0.0, 0.0, 0.0]),
            _row("c2", 30, "bench", [0.8, 0.2, 0.0, 0.0]),
            _row("c3", 20, "bench", [0.0, 1.0, 0.0, 0.0]),
            _row("c4", 40, "O'Reilly", [0.0, 0.0, 1.0, 0.0]),
            _row("c5", 50, "bench", [0.0, 0.0, 0.0, 0.0]),
        ]
        _seed_table(tmp_path, rows)

        queries = [
            [0.95, 0.05, 0.0, 0.0],
            [0.90, 0.10, 0.0, 0.0],
            [0.05, 0.95, 0.0, 0.0],
        ]
        assert _run_overlap(queries, backend="python") == _run_overlap(queries, backend="rust") == 10
        # Excluding doc 10 drops its nearest-neighbor matches without falling back to doc 30.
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
        # Exact threshold boundary (1/3 vs 1/2).
        two_q = [[0.95, 0.05, 0.0, 0.0], [0.05, 0.95, 0.0, 0.0]]
        assert (
            _run_overlap(two_q, backend="python", threshold=0.5)
            == _run_overlap(two_q, backend="rust", threshold=0.5)
            == 10
        )
        # Reverse query order reverses tie-break winner deterministically.
        two_q_rev = [[0.05, 0.95, 0.0, 0.0], [0.95, 0.05, 0.0, 0.0]]
        assert (
            _run_overlap(two_q_rev, backend="python", threshold=0.5)
            == _run_overlap(two_q_rev, backend="rust", threshold=0.5)
            == 20
        )
        # Zero-norm queries match nothing.
        zero_q = [[0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0]]
        assert _run_overlap(zero_q, backend="python") == _run_overlap(zero_q, backend="rust") is None
        # Anti-correlated query (all cosine similarities < 0) selects least-negative match.
        neg_q = [[-0.2, -1.0, 0.0, 0.0]]
        assert _run_overlap(neg_q, backend="python") == _run_overlap(neg_q, backend="rust") == 10
        # Course filter with single quote and global (course=None) search.
        quote_q = [[0.0, 0.0, 1.0, 0.0]]
        assert (
            _run_overlap(quote_q, backend="python", course="O'Reilly")
            == _run_overlap(quote_q, backend="rust", course="O'Reilly")
            == 40
        )
        assert (
            _run_overlap(quote_q, backend="python", course=None)
            == _run_overlap(quote_q, backend="rust", course=None)
            == 40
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
            patch("scholarai.storage.vectors.importlib.import_module", side_effect=ImportError("missing")),
        ):
            with pytest.raises(RuntimeError, match="scholar_rust"):
                detect_overlapping_document([[1.0, 0.0]], ["q"], [1], course="bench")
    finally:
        s.duplicate_detection.backend = orig


def test_overlap_rust_invalid_inputs_raise_value_error() -> None:
    import scholar_rust

    with pytest.raises(ValueError, match="threshold"):
        scholar_rust.detect_overlapping_doc([], [], [], threshold=1.5)
    with pytest.raises(ValueError, match="corpus_vecs"):
        scholar_rust.detect_overlapping_doc([[1.0, 0.0]], [[1.0, 0.0]], [])


def test_default_overlap_backend_is_rust_and_python_rollback_works(tmp_path) -> None:
    s = get_settings()
    assert s.duplicate_detection.backend == "rust"
    orig_data_dir = s.paths.data_dir
    try:
        _seed_table(tmp_path, [_row("c1", 10, "bench", [1.0, 0.0])])
        queries = [[0.9, 0.1]]
        assert _run_overlap(queries, backend="python") == _run_overlap(queries, backend="rust") == 10
    finally:
        s.paths.data_dir = orig_data_dir


def test_cluster_similar_vectors_matches_python_reference() -> None:
    import numpy as np
    import scholar_rust

    vecs = np.array(
        [
            [1.0, 0.0, 0.0],
            [0.0, 1.0, 0.0],
            [0.98, 0.1, 0.0],
            [0.0, 0.0, 0.0],
            [0.05, 0.99, 0.0],
        ],
        dtype=np.float32,
    )
    rust_clusters = scholar_rust.cluster_similar_vectors(vecs.ravel(), 3, threshold=0.85)
    assert rust_clusters == [[0, 2], [1, 4], [3]]

    with pytest.raises(ValueError, match="multiple of dim"):
        scholar_rust.cluster_similar_vectors(np.array([1.0, 0.0, 0.0], dtype=np.float32), 2)
