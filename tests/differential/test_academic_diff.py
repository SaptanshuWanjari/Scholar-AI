"""Differential tests verifying Rust (`scholar_rust`) vs Python fallback parity
for syllabus unit parsing, Course Outcome extraction, question markers, repetition
clustering, and concept matching.
"""

from __future__ import annotations

import pytest

import scholar_rust
from scholarai.ingest import academic


SAMPLE_SYLLABUS = """\
Course: Operating Systems

Course Outcomes:
1. Understand OS process scheduling and synchronization.
2. Apply Banker's algorithm for deadlock avoidance.
CO3: Analyze virtual memory page replacement policies.

Unit I: Process Management
Processes, threads, CPU scheduling, IPC.

Module 2 - Deadlocks
Resource allocation graphs, deadlock prevention, avoidance.

Unit IV: Memory Management
Paging, segmentation, virtual memory.
"""


def test_parse_syllabus_units_parity():
    rust_out = scholar_rust.parse_syllabus_units(SAMPLE_SYLLABUS)
    py_out = academic._py_parse_syllabus_units(SAMPLE_SYLLABUS)
    assert rust_out == py_out
    assert [u[0] for u in rust_out] == [1, 2, 4]


def test_extract_course_outcomes_parity():
    rust_out = scholar_rust.extract_course_outcomes(SAMPLE_SYLLABUS)
    py_out = academic._py_extract_course_outcomes(SAMPLE_SYLLABUS)
    assert rust_out == py_out
    assert [c[0] for c in rust_out] == ["CO1", "CO2", "CO3"]


@pytest.mark.parametrize(
    "text",
    [
        "OR Explain Banker's algorithm with example. [10 marks] (CO2, BL3)",
        "Define thrashing in virtual memory. 2 marks CO3 BL1",
        "Compare paging and segmentation.",
    ],
)
def test_extract_question_markers_parity(text: str):
    rust_out = scholar_rust.extract_question_markers(text)
    # Compare against Python fallback directly
    co_m = academic.re.search(r"\bCO\s*[-_.]?\s*(\d+)\b", text, academic.re.IGNORECASE)
    bl_m = academic.re.search(r"\b(?:BL|L)([1-6])\b", text, academic.re.IGNORECASE)
    mk_m = academic.re.search(r"\b(\d{1,3})\s*marks?\b", text, academic.re.IGNORECASE)
    upper = text.strip().upper()
    is_or = upper.startswith("OR ") or upper == "OR" or "(OR)" in upper or "\nOR\n" in upper
    py_out = (
        f"CO{int(co_m.group(1))}" if co_m else None,
        f"BL{bl_m.group(1)}" if bl_m else None,
        int(mk_m.group(1)) if mk_m else None,
        is_or,
    )
    assert rust_out == py_out


def test_cluster_repeated_texts_and_match_concepts():
    qs = [
        "Explain Banker's algorithm for deadlock avoidance.",
        "Explain Banker's algorithm for deadlock avoidance with example.",
        "What is virtual memory paging?",
    ]
    clusters = scholar_rust.cluster_repeated_texts(qs, 0.70)
    assert clusters == [[0, 1], [2]]

    concepts = ["Deadlock Avoidance", "Virtual Memory"]
    targets = [
        "Unit 1: Process Scheduling",
        "Unit 2: Deadlocks and Deadlock Avoidance",
        "Unit 3: Paging and Virtual Memory",
    ]
    matched = scholar_rust.match_concepts_to_targets(concepts, targets, 0.5)
    assert matched == [[1], [2]]


def test_rust_graph_subgraph_and_pagerank():
    nodes = [
        ("c1", "concept", 1.0),
        ("c2", "concept", 1.0),
        ("u1", "unit", 1.0),
    ]
    edges = [
        ("c1", "c2", "prerequisite", 0.9),
        ("c2", "u1", "belongs_to_unit", 0.8),
    ]
    sub_nodes, sub_edges = scholar_rust.query_subgraph(nodes, edges, "c1", 1, ["concept"])
    assert sub_nodes == ["c1", "c2"]
    assert sub_edges == [0]

    ranks = dict(scholar_rust.compute_pagerank(nodes, edges, 0.85, 20))
    assert abs(sum(ranks.values()) - 1.0) < 1e-6
