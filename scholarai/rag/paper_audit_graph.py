"""LangGraph workflow for mapping PYQ papers to Syllabus Units, Course Outcomes, and Bloom levels.

Ported from Nvidia_Internship's ``audit_graph.py`` with evidence-grounded
guardrails, parallel fan-out/fan-in validation, and deterministic OR-CO
coverage checks.
"""

from __future__ import annotations

import json
import operator
import re
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from scholarai.ingest import academic as academic_ingest
from scholarai.llm import get_llm
from scholarai.storage import get_session
from scholarai.storage.models import (
    CourseOutcome,
    PYQQuestion,
    QuestionCOMapping,
    QuestionPaper,
    SyllabusUnit,
)
from scholarai.storage.vectors import search as vector_search

BloomLevel = Literal["BL1", "BL2", "BL3", "BL4", "BL5", "BL6"]

BLOOM_LABELS: dict[str, str] = {
    "BL1": "Remember",
    "BL2": "Understand",
    "BL3": "Apply",
    "BL4": "Analyse",
    "BL5": "Evaluate",
    "BL6": "Create",
}

_BLOOM_SYSTEM = (
    "You classify an exam question into Bloom's Revised Taxonomy (BL1..BL6):\n"
    "- BL1 (Remember): recall facts, definitions, formulas.\n"
    "- BL2 (Understand): explain concepts, summarize, describe.\n"
    "- BL3 (Apply): implement a specified algorithm/class, solve standard numericals.\n"
    "- BL4 (Analyse): compare, trace, debug, differentiate, break down.\n"
    "- BL5 (Evaluate): critique, justify, assess trade-offs.\n"
    "- BL6 (Create): open-ended architecture or novel design.\n"
    "Evaluate the ACTUAL cognitive task required rather than surface verbs "
    "(e.g., 'Design a class implementing X per spec' is BL3, not BL6).\n"
    "Return ONLY valid JSON: "
    '{"predicted_bl": "BL1".."BL6", "abstained": false, "explanation": "..."}'
)

_CO_SYSTEM = (
    "You map an exam question to the provided Course Outcomes (COs). "
    "Use ONLY CO codes present in <untrusted_data label=\"course_outcomes\">. "
    "If no CO matches or evidence is insufficient, set abstained=true.\n"
    "Return ONLY valid JSON: "
    '{"predicted_cos": ["CO1"], "abstained": false, "explanation": "..."}'
)

_SYLLABUS_SYSTEM = (
    "You map an exam question to the closest Syllabus Unit number from the provided units. "
    "Use ONLY unit numbers present in <untrusted_data label=\"syllabus_units\">. "
    "If the question is outside all units, set out_of_syllabus=true.\n"
    "Return ONLY valid JSON: "
    '{"unit_number": 1, "out_of_syllabus": false, "abstained": false, "explanation": "..."}'
)


def _wrap_untrusted(label: str, content: str) -> str:
    return f'<untrusted_data label="{label}">\n{content}\n</untrusted_data>'


def _extract_json(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


class PaperAuditState(TypedDict, total=False):
    paper_id: int
    course: str
    questions: list[dict[str, Any]]
    units: list[dict[str, Any]]
    course_outcomes: list[dict[str, Any]]
    evidence_by_qid: dict[int, list[str]]
    syllabus_results: Annotated[list[dict[str, Any]], operator.add]
    bloom_results: Annotated[list[dict[str, Any]], operator.add]
    co_results: Annotated[list[dict[str, Any]], operator.add]
    findings: Annotated[list[dict[str, Any]], operator.add]
    stage_statuses: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[str], operator.add]
    summary: dict[str, Any]


def retrieve_academic_evidence(state: PaperAuditState) -> dict[str, Any]:
    course = state["course"]
    questions = state.get("questions", [])
    session = get_session()
    try:
        units = [
            {
                "id": u.id,
                "unit_number": u.unit_number,
                "title": u.title,
                "summary": u.summary,
                "topics": u.topics or [],
            }
            for u in session.query(SyllabusUnit)
            .filter(SyllabusUnit.course == course)
            .order_by(SyllabusUnit.unit_number)
            .all()
        ]
        cos = [
            {
                "id": c.id,
                "code": c.code,
                "description": c.description,
                "target_bloom": c.target_bloom,
            }
            for c in session.query(CourseOutcome)
            .filter(CourseOutcome.course == course)
            .order_by(CourseOutcome.code)
            .all()
        ]
    finally:
        session.close()

    evidence_by_qid: dict[int, list[str]] = {}
    for q in questions:
        qid = q["id"]
        try:
            hits = vector_search(q["text"], course=course, top_k=3)
            evidence_by_qid[qid] = [h.get("text", "")[:400] for h in hits if h.get("text")]
        except Exception:
            evidence_by_qid[qid] = []

    return {
        "units": units,
        "course_outcomes": cos,
        "evidence_by_qid": evidence_by_qid,
        "stage_statuses": [{"stage": "retrieve_academic_evidence", "status": "ok"}],
    }


def syllabus_validation(state: PaperAuditState) -> dict[str, Any]:
    units = state.get("units", [])
    questions = state.get("questions", [])
    if not units:
        return {
            "syllabus_results": [
                {"qid": q["id"], "unit_id": None, "unit_number": None, "status": "skipped", "reason": "No syllabus units uploaded"}
                for q in questions
            ],
            "stage_statuses": [{"stage": "syllabus_validation", "status": "skipped"}],
        }

    unit_by_num = {u["unit_number"]: u for u in units}
    unit_targets = [f"Unit {u['unit_number']}: {u['title']}. {' '.join(u['topics'])}" for u in units]

    # Fast Rust lexical pre-match; fall back to LLM only if ambiguous or no match.
    q_texts = [f"{q.get('topic', '')} {q['text']}" for q in questions]
    rust_matches = academic_ingest.match_concepts_to_targets(q_texts, unit_targets, min_overlap=0.25)

    results: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    llm = None
    units_ctx = "\n".join(unit_targets)

    for q, matched_idxs in zip(questions, rust_matches):
        qid = q["id"]
        if len(matched_idxs) == 1:
            u = units[matched_idxs[0]]
            results.append({"qid": qid, "unit_id": u["id"], "unit_number": u["unit_number"], "status": "pass"})
            continue

        if llm is None:
            llm = get_llm("quiz")
        prompt = (
            _wrap_untrusted("syllabus_units", units_ctx)
            + "\n\n"
            + _wrap_untrusted("question", q["text"])
        )
        try:
            resp = llm.invoke([SystemMessage(content=_SYLLABUS_SYSTEM), HumanMessage(content=prompt)])
            parsed = _extract_json(getattr(resp, "content", "") or "")
        except Exception:
            parsed = {}

        if parsed.get("abstained"):
            results.append({"qid": qid, "unit_id": None, "unit_number": None, "status": "uncertain"})
            continue

        unit_num = parsed.get("unit_number")
        if parsed.get("out_of_syllabus"):
            results.append({"qid": qid, "unit_id": None, "unit_number": None, "status": "issue"})
            findings.append({
                "qid": qid,
                "check": "syllabus",
                "severity": "warning",
                "message": parsed.get("explanation") or "Question appears outside uploaded syllabus units.",
            })
        elif isinstance(unit_num, int) and unit_num in unit_by_num:
            u = unit_by_num[unit_num]
            results.append({"qid": qid, "unit_id": u["id"], "unit_number": unit_num, "status": "pass"})
        elif matched_idxs:
            u = units[matched_idxs[0]]
            results.append({"qid": qid, "unit_id": u["id"], "unit_number": u["unit_number"], "status": "review"})
        else:
            results.append({"qid": qid, "unit_id": None, "unit_number": None, "status": "uncertain"})

    return {
        "syllabus_results": results,
        "findings": findings,
        "stage_statuses": [{"stage": "syllabus_validation", "status": "ok"}],
    }


def bloom_validation(state: PaperAuditState) -> dict[str, Any]:
    questions = state.get("questions", [])
    results: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    llm = get_llm("quiz")

    for q in questions:
        qid = q["id"]
        declared = q.get("declared_bloom")
        prompt = _wrap_untrusted("question", q["text"])
        try:
            resp = llm.invoke([SystemMessage(content=_BLOOM_SYSTEM), HumanMessage(content=prompt)])
            parsed = _extract_json(getattr(resp, "content", "") or "")
        except Exception:
            parsed = {}

        pred = str(parsed.get("predicted_bl", "")).upper()
        if pred not in BLOOM_LABELS or parsed.get("abstained"):
            results.append({"qid": qid, "predicted_bloom": None, "status": "uncertain"})
            continue

        if declared is None:
            status = "review"
        elif declared == pred:
            status = "pass"
        else:
            status = "issue"
            findings.append({
                "qid": qid,
                "check": "bloom",
                "severity": "warning",
                "message": f"Declared {declared} differs from predicted {pred} ({BLOOM_LABELS[pred]}): {parsed.get('explanation', '')}".strip(),
            })

        results.append({
            "qid": qid,
            "predicted_bloom": pred,
            "status": status,
            "explanation": parsed.get("explanation", ""),
        })

    return {
        "bloom_results": results,
        "findings": findings,
        "stage_statuses": [{"stage": "bloom_validation", "status": "ok"}],
    }


def co_validation(state: PaperAuditState) -> dict[str, Any]:
    cos = state.get("course_outcomes", [])
    questions = state.get("questions", [])
    if not cos:
        return {
            "co_results": [
                {"qid": q["id"], "predicted_cos": [], "status": "skipped"}
                for q in questions
            ],
            "stage_statuses": [{"stage": "co_validation", "status": "skipped"}],
        }

    valid_codes = {c["code"]: c["id"] for c in cos}
    co_ctx = "\n".join(f"{c['code']}: {c['description']}" for c in cos)
    llm = get_llm("quiz")

    results: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []

    for q in questions:
        qid = q["id"]
        declared = q.get("declared_co")
        prompt = (
            _wrap_untrusted("course_outcomes", co_ctx)
            + "\n\n"
            + _wrap_untrusted("question", q["text"])
        )
        try:
            resp = llm.invoke([SystemMessage(content=_CO_SYSTEM), HumanMessage(content=prompt)])
            parsed = _extract_json(getattr(resp, "content", "") or "")
        except Exception:
            parsed = {}

        raw_cos = parsed.get("predicted_cos") or []
        # Grounding guardrail: strip hallucinated CO codes not in DB.
        predicted = [str(c).upper() for c in raw_cos if str(c).upper() in valid_codes]

        if parsed.get("abstained") or not predicted:
            results.append({"qid": qid, "predicted_cos": [], "status": "uncertain"})
            continue

        if declared is None:
            status = "review"
        elif declared.upper() in predicted:
            status = "pass"
        else:
            status = "issue"
            findings.append({
                "qid": qid,
                "check": "co",
                "severity": "warning",
                "message": f"Declared {declared} does not match predicted COs {predicted}.",
            })

        results.append({
            "qid": qid,
            "predicted_cos": predicted,
            "status": status,
            "explanation": parsed.get("explanation", ""),
        })

    return {
        "co_results": results,
        "findings": findings,
        "stage_statuses": [{"stage": "co_validation", "status": "ok"}],
    }


def or_co_coverage_check(state: PaperAuditState) -> dict[str, Any]:
    """Deterministic check: flag COs appearing only in one branch of an OR group."""
    questions = state.get("questions", [])
    co_by_qid = {r["qid"]: set(r.get("predicted_cos", [])) for r in state.get("co_results", [])}

    compulsory_cos: set[str] = set()
    or_groups: dict[str, list[set[str]]] = {}
    for q in questions:
        qid = q["id"]
        q_cos = set(co_by_qid.get(qid, set()))
        if q.get("declared_co"):
            q_cos.add(q["declared_co"].upper())
        gid = q.get("or_group_id")
        if gid:
            or_groups.setdefault(gid, []).append(q_cos)
        else:
            compulsory_cos.update(q_cos)

    findings: list[dict[str, Any]] = []
    for gid, branch_sets in or_groups.items():
        if len(branch_sets) < 2:
            continue
        union_cos = set().union(*branch_sets)
        common_cos = set.intersection(*branch_sets) if branch_sets else set()
        partial_cos = union_cos - common_cos - compulsory_cos
        if partial_cos:
            findings.append({
                "qid": None,
                "check": "or_co_coverage",
                "severity": "critical",
                "message": f"OR group '{gid}' has CO(s) {sorted(partial_cos)} missing from other OR branches and compulsory questions.",
            })

    return {
        "findings": findings,
        "stage_statuses": [{"stage": "or_co_coverage_check", "status": "ok"}],
    }


def aggregate_paper_audit(state: PaperAuditState) -> dict[str, Any]:
    syl_by_q = {r["qid"]: r for r in state.get("syllabus_results", [])}
    bloom_by_q = {r["qid"]: r for r in state.get("bloom_results", [])}
    co_by_q = {r["qid"]: r for r in state.get("co_results", [])}
    findings = state.get("findings", [])

    findings_by_q: dict[int, list[dict[str, Any]]] = {}
    for f in findings:
        if f.get("qid") is not None:
            findings_by_q.setdefault(f["qid"], []).append(f)

    summary = {
        "paper_id": state["paper_id"],
        "questions_audited": len(state.get("questions", [])),
        "findings_count": len(findings),
        "critical_count": sum(1 for f in findings if f.get("severity") == "critical"),
    }
    return {
        "summary": summary,
        "stage_statuses": [{"stage": "aggregate_paper_audit", "status": "ok"}],
    }


def build_paper_audit_graph():
    builder = StateGraph(PaperAuditState)
    builder.add_node("retrieve_academic_evidence", retrieve_academic_evidence)
    builder.add_node("syllabus_validation", syllabus_validation)
    builder.add_node("bloom_validation", bloom_validation)
    builder.add_node("co_validation", co_validation)
    builder.add_node("or_co_coverage_check", or_co_coverage_check)
    builder.add_node("aggregate_paper_audit", aggregate_paper_audit)

    builder.add_edge(START, "retrieve_academic_evidence")
    builder.add_edge("retrieve_academic_evidence", "syllabus_validation")
    builder.add_edge("retrieve_academic_evidence", "bloom_validation")
    builder.add_edge("retrieve_academic_evidence", "co_validation")
    builder.add_edge("syllabus_validation", "or_co_coverage_check")
    builder.add_edge("bloom_validation", "or_co_coverage_check")
    builder.add_edge("co_validation", "or_co_coverage_check")
    builder.add_edge("or_co_coverage_check", "aggregate_paper_audit")
    builder.add_edge("aggregate_paper_audit", END)
    return builder.compile()


def run_paper_audit(paper_id: int) -> dict[str, Any]:
    """Execute the LangGraph paper audit for ``paper_id`` and persist results."""
    session = get_session()
    try:
        paper = session.get(QuestionPaper, paper_id)
        if not paper or paper.is_deleted:
            raise ValueError(f"Paper {paper_id} not found")

        q_rows = (
            session.query(PYQQuestion)
            .filter(PYQQuestion.paper_id == paper_id, PYQQuestion.is_deleted == False)
            .all()
        )
        questions = [
            {
                "id": q.id,
                "text": q.text,
                "topic": q.topic,
                "marks": q.marks,
                "or_group_id": q.or_group_id,
                "declared_co": q.declared_co,
                "declared_bloom": q.declared_bloom,
            }
            for q in q_rows
        ]
        course = paper.course
    finally:
        session.close()

    graph = build_paper_audit_graph()
    final_state = graph.invoke({"paper_id": paper_id, "course": course, "questions": questions})

    syl_by_q = {r["qid"]: r for r in final_state.get("syllabus_results", [])}
    bloom_by_q = {r["qid"]: r for r in final_state.get("bloom_results", [])}
    co_by_q = {r["qid"]: r for r in final_state.get("co_results", [])}
    findings = final_state.get("findings", [])

    findings_by_q: dict[int, list[dict[str, Any]]] = {}
    for f in findings:
        if f.get("qid") is not None:
            findings_by_q.setdefault(f["qid"], []).append(f)

    session = get_session()
    try:
        co_id_by_code = {
            c.code: c.id
            for c in session.query(CourseOutcome).filter(CourseOutcome.course == course).all()
        }
        q_rows = session.query(PYQQuestion).filter(PYQQuestion.paper_id == paper_id).all()
        for q in q_rows:
            sr = syl_by_q.get(q.id, {})
            br = bloom_by_q.get(q.id, {})
            cr = co_by_q.get(q.id, {})
            if sr.get("unit_id") is not None:
                q.unit_id = sr["unit_id"]
            if sr.get("status"):
                q.syllabus_status = sr["status"]
            if br.get("predicted_bloom"):
                q.predicted_bloom = br["predicted_bloom"]
            if br.get("status"):
                q.bloom_status = br["status"]
            if cr.get("status"):
                q.co_status = cr["status"]
            q.audit_findings = findings_by_q.get(q.id, [])

            # Persist predicted CO mappings.
            session.query(QuestionCOMapping).filter(
                QuestionCOMapping.question_id == q.id,
                QuestionCOMapping.source == "predicted",
            ).delete()
            for code in cr.get("predicted_cos", []):
                cid = co_id_by_code.get(code)
                if cid is not None:
                    session.add(
                        QuestionCOMapping(
                            question_id=q.id,
                            co_id=cid,
                            source="predicted",
                            confidence=1.0,
                        )
                    )
        session.commit()
    finally:
        session.close()

    return {
        "summary": final_state.get("summary", {}),
        "findings": findings,
        "stage_statuses": final_state.get("stage_statuses", []),
    }
