"""Stage 0 profiler for dense multi-page vector PDFs (F-2)."""

from __future__ import annotations

import hashlib
import json
import statistics
import tempfile
import time
from pathlib import Path

import fitz

from scholarai.config import get_settings
from scholarai.ingest.loaders import load_pdf


def _make_dense_pdf(path: Path, pages: int = 10, rects_per_page: int = 80) -> None:
    doc = fitz.open()
    for p in range(pages):
        page = doc.new_page(width=612, height=792)
        for i in range(15):
            page.insert_text(
                (50, 50 + i * 20),
                f"Page {p + 1} paragraph {i + 1}: Distributed systems consensus and vector indexing.",
                fontsize=10,
            )
        for r in range(rects_per_page):
            x = 50 + (r % 8) * 60
            y = 380 + (r // 8) * 35
            page.draw_rect(fitz.Rect(x, y, x + 45, y + 25), color=(0, 0, 0), width=1)
    doc.save(str(path))
    doc.close()


def main() -> None:
    s = get_settings()
    orig_ocr, orig_vis, orig_tbl = s.ingest.ocr_enabled, s.ingest.vision_enabled, s.ingest.tables_enabled
    s.ingest.ocr_enabled = False
    s.ingest.vision_enabled = False
    s.ingest.tables_enabled = False

    try:
        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "dense_10p.pdf"
            _make_dense_pdf(pdf_path, pages=10, rects_per_page=80)
            content_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()

            # Warmup
            load_pdf(pdf_path, content_hash)

            times_ms: list[float] = []
            for _ in range(5):
                t0 = time.perf_counter()
                pages = load_pdf(pdf_path, content_hash)
                times_ms.append((time.perf_counter() - t0) * 1000.0)

            times_ms.sort()
            print(
                json.dumps(
                    {
                        "pdf_bytes": pdf_path.stat().st_size,
                        "extracted_pages": len(pages),
                        "median_ms": round(statistics.median(times_ms), 3),
                        "p95_ms": round(times_ms[-1], 3),
                    },
                    indent=2,
                )
            )
    finally:
        s.ingest.ocr_enabled = orig_ocr
        s.ingest.vision_enabled = orig_vis
        s.ingest.tables_enabled = orig_tbl


if __name__ == "__main__":
    main()
