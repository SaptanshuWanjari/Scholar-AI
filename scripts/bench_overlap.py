"""Profiler for detect_overlapping_document and E2E ingest_file with duplicate_detection."""

from __future__ import annotations

import json
import platform
import shutil
import statistics
import subprocess
import tempfile
import time
import tracemalloc
from pathlib import Path

import lancedb
from langchain_core.embeddings import Embeddings

from scholarai.config import get_settings
from scholarai.ingest.pipeline import ingest_file
from scholarai.storage import init_db, reset_engine
from scholarai.storage.vectors import detect_overlapping_document

BENCH_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "bench"


class _DummyEmbeddings(Embeddings):
    """Deterministic 64-d dummy embeddings avoiding Ollama network calls."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for idx, _ in enumerate(texts):
            vec = [0.0] * 64
            vec[idx % 64] = 1.0
            vec[(idx + 17) % 64] = 0.5
            out.append(vec)
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def _seed_rows(n: int = 500) -> list[dict]:
    return [
        {
            "id": f"c_{i}",
            "document_id": (i % 5) + 1,
            "course": "bench",
            "title": "doc",
            "page": 1,
            "heading": "H",
            "chunk_index": i,
            "text": f"chunk {i}",
            "source_type": "text",
            "image_url": "",
            "original_payload": None,
            "csv_path": None,
            "vector": [0.01 * ((i + d) % 17) for d in range(64)],
        }
        for i in range(n)
    ]


def _bench_kernel(rows: list[dict], queries: list[list[float]], chunk_ids: list[str], doc_ids: list[int]) -> dict:
    s = get_settings()
    orig_data_dir = s.paths.data_dir
    orig_backend = s.duplicate_detection.backend
    try:
        with tempfile.TemporaryDirectory() as td:
            s.paths.data_dir = td
            db = lancedb.connect(str(s.lancedb_path))
            db.create_table("chunks", data=rows)

            results = {}
            for backend in ("python", "rust"):
                s.duplicate_detection.backend = backend  # type: ignore[assignment]
                detect_overlapping_document(queries[:10], chunk_ids[:10], doc_ids[:10], course="bench")

                times_ms: list[float] = []
                for _ in range(10):
                    t0 = time.perf_counter()
                    matched = detect_overlapping_document(queries, chunk_ids, doc_ids, course="bench")
                    times_ms.append((time.perf_counter() - t0) * 1000.0)

                tracemalloc.start()
                detect_overlapping_document(queries, chunk_ids, doc_ids, course="bench")
                _, peak_bytes = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                times_ms.sort()
                results[backend] = {
                    "matched_doc": matched,
                    "median_ms": round(statistics.median(times_ms), 3),
                    "p95_ms": round(times_ms[-1], 3),
                    "peak_py_traced_kb": round(peak_bytes / 1024.0, 2),
                }
    finally:
        s.paths.data_dir = orig_data_dir
        s.duplicate_detection.backend = orig_backend

    return {
        "store_chunks": len(rows),
        "query_chunks": len(queries),
        "speedup_x": round(results["python"]["median_ms"] / results["rust"]["median_ms"], 2),
        "results": results,
    }


def _bench_e2e_ingest(fixture_name: str, seed_rows: list[dict], *, iters: int = 5) -> dict:
    s = get_settings()
    orig_data_dir = s.paths.data_dir
    orig_dup_enabled = s.duplicate_detection.enabled
    orig_dup_backend = s.duplicate_detection.backend
    orig_threshold = s.duplicate_detection.overlap_threshold
    orig_meta = s.ingest.metadata_extraction
    orig_chunk_backend = s.chunking.backend

    src_file = BENCH_DIR / fixture_name
    emb = _DummyEmbeddings()
    results = {}

    try:
        s.duplicate_detection.enabled = True
        s.duplicate_detection.overlap_threshold = 0.99  # ensure full ingest path completes
        s.ingest.metadata_extraction = False
        s.chunking.backend = "rust"

        for backend in ("python", "rust"):
            s.duplicate_detection.backend = backend  # type: ignore[assignment]
            times_ms: list[float] = []
            # 1 warmup + `iters` measured runs, each with a clean pre-seeded store
            for run_idx in range(iters + 1):
                with tempfile.TemporaryDirectory() as td:
                    td_path = Path(td)
                    s.paths.data_dir = str(td_path / "data")
                    reset_engine()
                    init_db()
                    db = lancedb.connect(str(s.lancedb_path))
                    db.create_table("chunks", data=seed_rows)

                    target_file = td_path / fixture_name
                    shutil.copy2(src_file, target_file)

                    t0 = time.perf_counter()
                    status = ingest_file(target_file, "bench", embeddings=emb, rebuild_fts=False)
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    assert status == "indexed", f"unexpected status: {status}"
                    if run_idx > 0:
                        times_ms.append(elapsed_ms)
            times_ms.sort()
            results[backend] = {
                "median_ms": round(statistics.median(times_ms), 3),
                "p95_ms": round(times_ms[-1], 3),
            }
    finally:
        reset_engine()
        s.paths.data_dir = orig_data_dir
        s.duplicate_detection.enabled = orig_dup_enabled
        s.duplicate_detection.backend = orig_dup_backend
        s.duplicate_detection.overlap_threshold = orig_threshold
        s.ingest.metadata_extraction = orig_meta
        s.chunking.backend = orig_chunk_backend

    return {
        "fixture": fixture_name,
        "seed_chunks": len(seed_rows),
        "speedup_x": round(results["python"]["median_ms"] / results["rust"]["median_ms"], 2),
        "results": results,
    }


def main() -> None:
    rows = _seed_rows(500)
    queries = [[0.01 * ((i + d) % 17) for d in range(64)] for i in range(100)]
    chunk_ids = [f"q_{i}" for i in range(100)]
    doc_ids = [99] * 100

    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    rustc_ver = subprocess.check_output(["rustc", "--version"], text=True).strip()
    payload = {
        "commit": commit,
        "python": platform.python_version(),
        "rustc": rustc_ver,
        "kernel": _bench_kernel(rows, queries, chunk_ids, doc_ids),
        "e2e_ingest": [
            _bench_e2e_ingest("medium_lecture.md", rows),
            _bench_e2e_ingest("large_corpus.txt", rows),
        ],
    }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
