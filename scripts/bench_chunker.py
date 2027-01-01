"""Phase 2 benchmark: compare Python vs Rust chunk_pages in release mode."""

from __future__ import annotations

import json
import platform
import statistics
import subprocess
import time
import tracemalloc
from pathlib import Path

from scholarai.config import get_settings
from scholarai.ingest.chunker import chunk_pages
from scholarai.ingest.loaders import load_markdown

BENCH_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "bench"


def _bench_backend(pages, backend: str, *, warmup: int = 3, iters: int = 25) -> dict:
    s = get_settings()
    orig = s.chunking.backend
    s.chunking.backend = backend  # type: ignore[assignment]
    try:
        for _ in range(warmup):
            chunk_pages(pages)
        # Measure latency without tracemalloc hook overhead.
        times_ms: list[float] = []
        for _ in range(iters):
            t0 = time.perf_counter()
            out = chunk_pages(pages)
            times_ms.append((time.perf_counter() - t0) * 1000.0)
        # Measure peak Python traced memory in a separate pass.
        tracemalloc.start()
        chunk_pages(pages)
        _, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    finally:
        s.chunking.backend = orig

    times_ms.sort()
    p95_idx = min(len(times_ms) - 1, int(0.95 * len(times_ms)))
    return {
        "chunks": len(out),
        "median_ms": round(statistics.median(times_ms), 4),
        "p95_ms": round(times_ms[p95_idx], 4),
        "peak_py_traced_kb": round(peak_bytes / 1024.0, 2),
    }


def main() -> None:
    fixtures = ["small_note.md", "medium_lecture.md", "unicode_mixed.md", "large_corpus.txt"]
    results = {}
    for name in fixtures:
        pages = load_markdown(BENCH_DIR / name, "bench")
        py_res = _bench_backend(pages, "python")
        rs_res = _bench_backend(pages, "rust")
        speedup = round(py_res["median_ms"] / rs_res["median_ms"], 2) if rs_res["median_ms"] > 0 else None
        results[name] = {
            "python": py_res,
            "rust": rs_res,
            "speedup_x": speedup,
        }
    commit = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    print(
        json.dumps(
            {
                "commit": commit,
                "python": platform.python_version(),
                "results": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
