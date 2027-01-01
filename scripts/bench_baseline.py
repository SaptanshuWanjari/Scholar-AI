"""Phase 0 baseline profiling script for Scholar-AI.

Measures pure Python CPU operations separately from LanceDB disk I/O and
without calling Ollama inference, on deterministic synthetic fixtures.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import statistics
import subprocess
import tempfile
import time
import tracemalloc
from pathlib import Path

from scholarai.ingest.chunker import chunk_pages
from scholarai.ingest.loaders import Page, load_markdown, load_pdf
from scholarai.rag.nodes.reranker import _parse_scores
from scholarai.rag.nodes.verifier import _split_into_sentences

BENCH_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "bench"
SAMPLE_PDF = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "sample.pdf"


def _bench(fn, *, warmup: int = 3, iters: int = 20) -> dict:
    for _ in range(warmup):
        fn()
    times_ms: list[float] = []
    tracemalloc.start()
    for _ in range(iters):
        t0 = time.perf_counter()
        fn()
        times_ms.append((time.perf_counter() - t0) * 1000.0)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    times_ms.sort()
    p95_idx = min(len(times_ms) - 1, int(0.95 * len(times_ms)))
    return {
        "iters": iters,
        "warmup": warmup,
        "median_ms": round(statistics.median(times_ms), 4),
        "p95_ms": round(times_ms[p95_idx], 4),
        "min_ms": round(times_ms[0], 4),
        "max_ms": round(times_ms[-1], 4),
        "peak_traced_kb": round(peak_bytes / 1024.0, 2),
    }


def _rrf_fuse(vec_rows: list[dict], fts_rows: list[dict], top_k: int = 10) -> list[dict]:
    """Isolated copy of the RRF fusion loop in scholarai/storage/vectors.py."""
    k = 60
    scores: dict[str, float] = {}
    by_id: dict[str, dict] = {}
    for rank, row in enumerate(vec_rows):
        cid = row["id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        by_id.setdefault(cid, row)
    for rank, row in enumerate(fts_rows):
        cid = row["id"]
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank + 1)
        by_id.setdefault(cid, row)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [by_id[cid] for cid, _ in ranked[:top_k]]


def main() -> None:
    fixtures = sorted(p for p in BENCH_DIR.iterdir() if p.suffix in {".md", ".txt"})
    checksums = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in fixtures
    }

    loaded_pages: dict[str, list[Page]] = {
        p.name: load_markdown(p, checksums[p.name]) for p in fixtures
    }
    raw_texts: dict[str, str] = {
        p.name: p.read_text(encoding="utf-8") for p in fixtures
    }

    results: dict[str, dict] = {}

    # 1. File SHA-256 hashing
    results["sha256_all_fixtures"] = _bench(
        lambda: [hashlib.sha256(p.read_bytes()).hexdigest() for p in fixtures],
        warmup=3,
        iters=20,
    )

    # 2. Markdown loading
    for p in fixtures:
        results[f"load_markdown:{p.name}"] = _bench(
            lambda path=p, h=checksums[p.name]: load_markdown(path, h), warmup=3, iters=15
        )

    # 3. Sample PDF loading (if present)
    if SAMPLE_PDF.exists():
        results["load_pdf:sample.pdf"] = _bench(
            lambda: load_pdf(SAMPLE_PDF, "benchhash"), warmup=2, iters=10
        )

    # 4. Chunking (pure CPU)
    for name, pages in loaded_pages.items():
        results[f"chunk_pages:{name}"] = _bench(
            lambda pg=pages: chunk_pages(pg), warmup=3, iters=20
        )

    # 5. Sentence splitting (verifier helper) on medium + large
    results["split_sentences:medium_lecture.md"] = _bench(
        lambda: _split_into_sentences(raw_texts["medium_lecture.md"]),
        warmup=3,
        iters=15,
    )
    results["split_sentences:large_corpus.txt"] = _bench(
        lambda: _split_into_sentences(raw_texts["large_corpus.txt"]),
        warmup=2,
        iters=10,
    )

    # 6. Reranker score JSON parsing
    sample_json = '{"0": 9.5, "1": 4, "2": 7.2, "3": 1, "4": 8.0}'
    results["parse_scores:json"] = _bench(
        lambda: _parse_scores(sample_json, 10), warmup=5, iters=50
    )

    # 7. RRF fusion on 200-item synthetic candidate lists
    vec_rows = [{"id": f"c_{i}", "text": "x"} for i in range(200)]
    fts_rows = [{"id": f"c_{199 - i}", "text": "x"} for i in range(200)]
    results["rrf_fuse:200x200"] = _bench(
        lambda: _rrf_fuse(vec_rows, fts_rows, top_k=10), warmup=5, iters=50
    )

    # 8. LanceDB add + search with deterministic 64-d dummy vectors (isolates LanceDB I/O)
    import lancedb

    all_chunks = chunk_pages(loaded_pages["medium_lecture.md"])
    for idx, ch in enumerate(all_chunks):
        ch["id"] = f"chunk_{idx}"
        ch["document_id"] = 1
        ch["course"] = "bench"
        ch["title"] = "medium_lecture"
        ch["vector"] = [0.01 * ((idx + d) % 13) for d in range(64)]

    with tempfile.TemporaryDirectory() as tmp:
        db = lancedb.connect(tmp)
        t0 = time.perf_counter()
        tbl = db.create_table("chunks", data=all_chunks)
        lancedb_create_ms = (time.perf_counter() - t0) * 1000.0
        qvec = [0.05] * 64
        results["lancedb_vector_search:medium"] = _bench(
            lambda: tbl.search(qvec).limit(5).to_list(), warmup=2, iters=15
        )
        results["lancedb_create_table:medium"] = {
            "iters": 1,
            "warmup": 0,
            "median_ms": round(lancedb_create_ms, 4),
            "chunk_count": len(all_chunks),
        }

    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    report = {
        "environment": {
            "commit": commit,
            "python": platform.python_version(),
            "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "checksums": checksums,
        "chunk_counts": {k: len(chunk_pages(v)) for k, v in loaded_pages.items()},
        "results": results,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
