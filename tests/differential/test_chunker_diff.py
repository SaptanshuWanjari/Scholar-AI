"""Differential tests comparing Python and Rust chunker backends."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from scholarai.config import get_settings
from scholarai.ingest.chunker import chunk_pages
from scholarai.ingest.loaders import Page, load_markdown

BENCH_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "bench"


def _run_with_backend(pages: list[Page], backend: str, chunk_size: int = 800, chunk_overlap: int = 120) -> list[dict]:
    s = get_settings()
    orig_backend = s.chunking.backend
    orig_size = s.chunking.chunk_size
    orig_overlap = s.chunking.chunk_overlap
    try:
        s.chunking.backend = backend  # type: ignore[assignment]
        s.chunking.chunk_size = chunk_size
        s.chunking.chunk_overlap = chunk_overlap
        return chunk_pages(pages)
    finally:
        s.chunking.backend = orig_backend
        s.chunking.chunk_size = orig_size
        s.chunking.chunk_overlap = orig_overlap


@pytest.mark.parametrize(
    "pages",
    [
        [],
        [Page(page_number=1, title="Empty", heading="H", text="")],
        [Page(page_number=1, title="WS", heading="H", text="   \n\n  \t \n\n ")],
        [Page(page_number=1, title="Word", heading="H", text="hello")],
        [Page(page_number=1, title="Exact", heading="H", text="aaaaa\n\nbbbbb\n\ncc")],
        [Page(page_number=1, title="Unicode", heading="H", text="📚🚀✨🔥💡" * 50)],
        [Page(page_number=1, title="Mixed", heading="H", text="Devanagari संगणक\n\nCJK データベース\n\n" + "x" * 950)],
        [
            Page(page_number=1, title="M", heading="Table", text="| a | b |", source_type="table", csv_path="/tmp/t.csv"),
            Page(page_number=2, title="M", heading="Text", text="Para one.\n\nPara two."),
            Page(page_number=3, title="M", heading="Img", text="Diagram desc", source_type="diagram", image_url="/img/1.png"),
        ],
    ],
)
@pytest.mark.parametrize(
    ("chunk_size", "chunk_overlap"),
    [(800, 120), (10, 0), (10, 3), (5, 8)],
)
def test_chunk_pages_python_rust_exact_parity(
    pages: list[Page], chunk_size: int, chunk_overlap: int
) -> None:
    py_out = _run_with_backend(pages, "python", chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    rs_out = _run_with_backend(pages, "rust", chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    assert rs_out == py_out


@pytest.mark.parametrize(
    "fixture_name",
    ["small_note.md", "medium_lecture.md", "large_corpus.txt", "unicode_mixed.md"],
)
def test_chunk_pages_bench_fixtures_parity(fixture_name: str) -> None:
    path = BENCH_DIR / fixture_name
    pages = load_markdown(path, "bench")
    py_out = _run_with_backend(pages, "python")
    rs_out = _run_with_backend(pages, "rust")
    assert rs_out == py_out


def test_rust_backend_fails_visibly_when_extension_missing() -> None:
    pages = [Page(page_number=1, title="T", heading="H", text="Hello world.")]
    with patch("scholarai.ingest.chunker.importlib.import_module", side_effect=ImportError("missing")):
        with pytest.raises(RuntimeError, match="scholar_rust"):
            _run_with_backend(pages, "rust")


def test_rust_invalid_chunk_size_maps_to_value_error() -> None:
    import scholar_rust

    with pytest.raises(ValueError, match="chunk_size"):
        scholar_rust.chunk_text("hello", 0, 0)


def test_default_backend_is_rust_and_python_rollback_works() -> None:
    s = get_settings()
    assert s.chunking.backend == "rust"
    pages = [Page(page_number=1, title="T", heading="H", text="Rollback check.")]
    assert _run_with_backend(pages, "python") == _run_with_backend(pages, "rust")
