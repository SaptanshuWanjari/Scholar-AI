"""Integration tests for Syllabus + Course Outcomes + Bloom + Knowledge Graph + Paper Audit."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

from scholarai.storage import get_session
from scholarai.storage.models import Concept, PYQQuestion, QuestionPaper


class _FakeLLM:
    def invoke(self, messages):
        sys_txt = messages[0].content.lower()
        human_txt = messages[1].content
        if "bloom" in sys_txt:
            return SimpleNamespace(
                content=json.dumps(
                    {"predicted_bl": "BL3", "abstained": False, "explanation": "Requires applying algorithm."}
                )
            )
        if "course outcomes" in sys_txt:
            # Include a hallucinated CO99 to verify guardrail strips it.
            return SimpleNamespace(
                content=json.dumps(
                    {"predicted_cos": ["CO2", "CO99"], "abstained": False, "explanation": "Matches CO2."}
                )
            )
        if "syllabus unit" in sys_txt:
            return SimpleNamespace(
                content=json.dumps(
                    {"unit_number": 2, "out_of_syllabus": False, "abstained": False, "explanation": "Deadlocks unit."}
                )
            )
        return SimpleNamespace(content="{}")


def test_syllabus_upload_and_outcomes_and_kg(client):
    syllabus_md = (
        "# Operating Systems\n\n"
        "Course Outcomes:\n"
        "1. Understand OS process scheduling.\n"
        "2. Apply Banker's algorithm for deadlock avoidance.\n\n"
        "Unit I: Process Management\nProcesses, threads, scheduling.\n\n"
        "Unit II: Deadlocks\nDeadlock avoidance, Banker's algorithm.\n"
    )
    res = client.post(
        "/api/courses/OS101/syllabus/upload",
        files={"file": ("os_syllabus.md", syllabus_md.encode("utf-8"), "text/markdown")},
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["units"] == 2
    assert body["outcomes"] == 2

    units = client.get("/api/courses/OS101/syllabus").json()
    assert len(units) == 2
    assert units[1]["unitNumber"] == 2
    assert units[1]["title"] == "Deadlocks"

    cos = client.get("/api/courses/OS101/outcomes").json()
    assert [c["code"] for c in cos] == ["CO1", "CO2"]

    # Upsert an extra CO manually with targetBloom.
    put_res = client.put(
        "/api/courses/OS101/outcomes",
        json=[{"code": "CO3", "description": "Analyze virtual memory", "targetBloom": "BL4"}],
    )
    assert put_res.status_code == 200
    assert put_res.json()[0]["targetBloom"] == "BL4"

    # Seed a Concept so KG linking creates belongs_to_unit / maps_to_co edges.
    session = get_session()
    try:
        session.add(
            Concept(
                name="Banker's Algorithm",
                description="Deadlock avoidance algorithm",
                course="OS101",
            )
        )
        session.commit()
    finally:
        session.close()

    kg = client.get("/api/knowledge-graph?course=OS101").json()
    assert kg["source"] == "rust_embedded"
    node_types = {n["nodeType"] for n in kg["nodes"]}
    edge_types = {e["edgeType"] for e in kg["edges"]}
    assert {"concept", "unit", "co"} <= node_types
    assert "belongs_to_unit" in edge_types
    assert "maps_to_co" in edge_types

    # Verify Neo4j sync fails gracefully with 503 when disabled
    sync_res = client.post("/api/knowledge/neo4j/sync?course=OS101")
    assert sync_res.status_code == 503


def test_paper_audit_langgraph_and_pyq_analysis(client):
    # Upload syllabus first
    syllabus_md = (
        "Course Outcomes:\n"
        "CO1: Recall OS concepts.\n"
        "CO2: Apply Banker's algorithm for deadlock avoidance.\n\n"
        "Unit 1: Intro\nOS basics.\n\n"
        "Unit 2: Deadlocks\nBanker's algorithm, deadlock avoidance.\n"
    )
    client.post(
        "/api/courses/OS202/syllabus/upload",
        files={"file": ("syl.md", syllabus_md.encode("utf-8"), "text/markdown")},
    )

    # Seed a paper with an OR group that triggers critical OR-CO coverage warning
    session = get_session()
    try:
        paper = QuestionPaper(course="OS202", title="Midterm 2025", year=2025, question_count=3)
        session.add(paper)
        session.flush()
        q1 = PYQQuestion(
            paper_id=paper.id,
            course="OS202",
            year=2025,
            text="Explain Banker's algorithm for deadlock avoidance.",
            topic="Deadlocks",
            difficulty="Medium",
            qtype="explanation",
            marks=10,
            or_group_id="g1",
            declared_co="CO2",
            declared_bloom="BL3",
        )
        q2 = PYQQuestion(
            paper_id=paper.id,
            course="OS202",
            year=2025,
            text="Explain Banker's algorithm for deadlock avoidance with example.",
            topic="Deadlocks",
            difficulty="Medium",
            qtype="explanation",
            marks=10,
            or_group_id="g1",
            declared_co="CO1",
            declared_bloom="BL2",
        )
        session.add_all([q1, q2])
        session.commit()
        paper_id = paper.id
    finally:
        session.close()

    with patch("scholarai.rag.paper_audit_graph.get_llm", return_value=_FakeLLM()):
        audit_res = client.post(f"/api/pyq/papers/{paper_id}/audit")

    assert audit_res.status_code == 200, audit_res.text
    audit = audit_res.json()
    assert audit["summary"]["questions_audited"] == 2
    assert any(f["check"] == "bloom" for f in audit["findings"])

    # Verify analysis endpoint returns Bloom, CO, Unit, and Rust repeatClusters
    analysis = client.get("/api/pyq/analysis?course=OS202").json()
    assert any(b["level"] == "BL3" and b["count"] == 2 for b in analysis["bloomDistribution"])
    assert any(c["code"] == "CO2" and c["questions"] == 2 for c in analysis["coCoverage"])
    assert any(u["unitNumber"] == 2 and u["questions"] == 2 for u in analysis["unitCoverage"])
    assert len(analysis["repeatClusters"]) == 1
    assert analysis["repeatClusters"][0]["count"] == 2


def test_global_search_and_reading_search(client, tmp_path):
    from scholarai.storage.models import Document

    sample_file = tmp_path / "color_notes.md"
    sample_file.write_text("# Chapter 8\nCOLOR IMAGE PROCESSING and RGB color model.\n", encoding="utf-8")

    session = get_session()
    try:
        doc = Document(
            path=str(sample_file),
            title="Color Image Processing",
            file_type="md",
            content_hash="abc123",
            summary="RGB and CMY color models",
        )
        session.add(doc)
        session.commit()
        doc_id = doc.id
    finally:
        session.close()

    # Global search works even if embeddings fail (falls back to SQLite + hybrid)
    with patch("scholarai.llm.get_embeddings", side_effect=RuntimeError("offline")):
        s_res = client.get("/api/search?q=Color")
    assert s_res.status_code == 200
    assert any(r["title"] == "Color Image Processing" for r in s_res.json())

    # Reading in-document search finds matches directly from the file
    r_res = client.get(f"/api/reading/{doc_id}/search?q=color")
    assert r_res.status_code == 200
    assert len(r_res.json()) >= 1
    assert r_res.json()[0]["page"] == 1
