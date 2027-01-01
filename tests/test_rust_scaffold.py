"""Integration smoke tests for the Phase 1 Rust/PyO3 scaffold."""

from __future__ import annotations

import importlib


def test_scholar_rust_imports_and_pings() -> None:
    scholar_rust = importlib.import_module("scholar_rust")
    assert scholar_rust.ping() == "scholar-text-ok"
