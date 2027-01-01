"""Stage 0 profiler for detect_overlapping_document N-query cost (F-3)."""

from __future__ import annotations

import json
import statistics
import tempfile
import time

import lancedb

from scholarai.config import get_settings
from scholarai.storage.vectors import detect_overlapping_document


def main() -> None:
    s = get_settings()
    orig_data_dir = s.paths.data_dir

    rows = [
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
        for i in range(500)
    ]
    queries = [[0.01 * ((i + d) % 17) for d in range(64)] for i in range(100)]
    chunk_ids = [f"q_{i}" for i in range(100)]
    doc_ids = [99] * 100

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
                for _ in range(5):
                    t0 = time.perf_counter()
                    matched = detect_overlapping_document(queries, chunk_ids, doc_ids, course="bench")
                    times_ms.append((time.perf_counter() - t0) * 1000.0)

                times_ms.sort()
                results[backend] = {
                    "matched_doc": matched,
                    "median_ms": round(statistics.median(times_ms), 3),
                    "p95_ms": round(times_ms[-1], 3),
                }

            speedup = round(results["python"]["median_ms"] / results["rust"]["median_ms"], 2)
            print(
                json.dumps(
                    {
                        "store_chunks": len(rows),
                        "query_chunks": len(queries),
                        "speedup_x": speedup,
                        "results": results,
                    },
                    indent=2,
                )
            )
    finally:
        s.paths.data_dir = orig_data_dir


if __name__ == "__main__":
    main()
