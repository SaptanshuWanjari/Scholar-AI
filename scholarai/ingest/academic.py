"""Academic syllabus, Course Outcome (CO), and question-marker parsing.

Delegates CPU-heavy deterministic parsing, similarity clustering, and concept
matching to ``scholar_rust`` when the Rust backend is configured, while
preserving pure-Python fallback implementations per ``AGENTS.md``.
"""

from __future__ import annotations

import importlib
import re
from typing import Any

from scholarai.config import get_settings
from scholarai.storage import get_session
from scholarai.storage.models import CourseOutcome, SyllabusUnit

_ROMAN_VAL = {"I": 1, "V": 5, "X": 10}
_UNIT_RE = re.compile(
    r"^\s*(?:unit|module|chapter)\s*[-:]?\s*([a-z0-9ivx]+)(?:\s*[:.\-–—]\s*(.*))?$",
    re.IGNORECASE,
)
_CO_LINE_RE = re.compile(r"^\s*CO\s*[-_.]?\s*(\d+)\s*[:.\-–—)]?\s*(.+)$", re.IGNORECASE)
_CO_SEC_START = re.compile(r"^\s*(?:course\s+outcomes?|outcomes?)\s*[:\-–—]*\s*$", re.IGNORECASE)
_CO_SEC_END = re.compile(
    r"^\s*(?:text\s*books?|reference\s*books?|syllabus|course\s+objectives?|unit\s+[-:]?\s*[a-z0-9ivx]+)",
    re.IGNORECASE,
)
_NUM_CO_RE = re.compile(r"^\s*(\d+)\s*[.)]\s*(.+)$")


def _import_rust():
    try:
        return importlib.import_module("scholar_rust")
    except ImportError as exc:
        raise RuntimeError(
            "Rust backend is selected, but 'scholar_rust' could not be imported. "
            "Build it with `uv run maturin develop --manifest-path rust/crates/scholar-python/Cargo.toml`."
        ) from exc


def _use_rust() -> bool:
    return get_settings().chunking.backend == "rust"


def _roman_to_int(token: str) -> int | None:
    if token.isdigit():
        n = int(token)
        return n if n > 0 else None
    upper = token.strip().upper()
    if not upper or any(c not in _ROMAN_VAL for c in upper):
        return None
    total = 0
    for i, ch in enumerate(upper):
        cur = _ROMAN_VAL[ch]
        nxt = _ROMAN_VAL[upper[i + 1]] if i + 1 < len(upper) else 0
        total = total - cur if cur < nxt else total + cur
    return total if 1 <= total <= 39 else None


def _py_parse_syllabus_units(text: str) -> list[tuple[int, str, str]]:
    units: list[tuple[int, str, list[str]]] = []
    current: tuple[int, str, list[str]] | None = None
    for line in text.splitlines():
        m = _UNIT_RE.match(line)
        if m:
            num = _roman_to_int(m.group(1))
            if num is not None:
                if current is not None:
                    units.append((current[0], current[1], current[2]))
                title = (m.group(2) or "").strip() or f"Unit {num}"
                current = (num, title, [])
                continue
        if current is not None:
            current[2].append(line.rstrip())
    if current is not None:
        units.append((current[0], current[1], current[2]))
    return [(n, t, "\n".join(b).strip()) for n, t, b in units]


def _py_extract_course_outcomes(text: str) -> list[tuple[str, str]]:
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    in_sec = False
    for line in text.splitlines():
        m = _CO_LINE_RE.match(line)
        if m:
            code = f"CO{int(m.group(1))}"
            desc = m.group(2).strip()
            if desc and code not in seen:
                seen.add(code)
                out.append((code, desc))
            continue
        if _CO_SEC_START.match(line):
            in_sec = True
            continue
        if in_sec:
            if _CO_SEC_END.match(line):
                in_sec = False
                continue
            nm = _NUM_CO_RE.match(line)
            if nm:
                code = f"CO{int(nm.group(1))}"
                desc = nm.group(2).strip()
                if desc and code not in seen:
                    seen.add(code)
                    out.append((code, desc))
    return out


def parse_syllabus_units(text: str) -> list[tuple[int, str, str]]:
    if _use_rust():
        return _import_rust().parse_syllabus_units(text)
    return _py_parse_syllabus_units(text)


def extract_course_outcomes(text: str) -> list[tuple[str, str]]:
    if _use_rust():
        return _import_rust().extract_course_outcomes(text)
    return _py_extract_course_outcomes(text)


def extract_question_markers(text: str) -> tuple[str | None, str | None, int | None, bool]:
    if _use_rust():
        return _import_rust().extract_question_markers(text)
    co_m = re.search(r"\bCO\s*[-_.]?\s*(\d+)\b", text, re.IGNORECASE)
    bl_m = re.search(r"\b(?:BL|L)([1-6])\b", text, re.IGNORECASE)
    mk_m = re.search(r"\b(\d{1,3})\s*marks?\b", text, re.IGNORECASE)
    upper = text.strip().upper()
    is_or = upper.startswith("OR ") or upper == "OR" or "(OR)" in upper or "\nOR\n" in upper
    return (
        f"CO{int(co_m.group(1))}" if co_m else None,
        f"BL{bl_m.group(1)}" if bl_m else None,
        int(mk_m.group(1)) if mk_m else None,
        is_or,
    )


def cluster_repeated_texts(texts: list[str], threshold: float = 0.70) -> list[list[int]]:
    if not texts:
        return []
    if _use_rust():
        return _import_rust().cluster_repeated_texts(texts, threshold)
    # Minimal Python fallback
    toks = [set(re.findall(r"[a-z0-9]{2,}", t.lower())) for t in texts]
    n = len(texts)
    adj: list[list[int]] = [[] for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            u = len(toks[i] | toks[j])
            sim = (len(toks[i] & toks[j]) / u) if u else 1.0
            if sim >= threshold:
                adj[i].append(j)
                adj[j].append(i)
    seen = [False] * n
    comps: list[list[int]] = []
    for s in range(n):
        if seen[s]:
            continue
        stack, comp = [s], []
        seen[s] = True
        while stack:
            u = stack.pop()
            comp.append(u)
            for v in adj[u]:
                if not seen[v]:
                    seen[v] = True
                    stack.append(v)
        comps.append(sorted(comp))
    return comps


def match_concepts_to_targets(
    concepts: list[str], targets: list[str], min_overlap: float = 0.5
) -> list[list[int]]:
    if not concepts or not targets:
        return [[] for _ in concepts]
    if _use_rust():
        return _import_rust().match_concepts_to_targets(concepts, targets, min_overlap)
    t_lows = [t.lower() for t in targets]
    t_toks = [set(re.findall(r"[a-z0-9]{2,}", t)) for t in t_lows]
    out: list[list[int]] = []
    for c in concepts:
        cl = c.strip().lower()
        ct = set(re.findall(r"[a-z0-9]{2,}", cl))
        matched = []
        for idx, (tl, tt) in enumerate(zip(t_lows, t_toks)):
            if (cl and cl in tl) or (ct and len(ct & tt) / len(ct) >= min_overlap):
                matched.append(idx)
        out.append(matched)
    return out


def _extract_unit_topics(body: str, limit: int = 8) -> list[str]:
    """Extract concise topic phrases from unit body text."""
    parts = re.split(r"[,;\n•\-]+", body)
    topics: list[str] = []
    seen: set[str] = set()
    for p in parts:
        cleaned = re.sub(r"\s+", " ", p).strip(" .:")
        if 3 <= len(cleaned) <= 80:
            key = cleaned.lower()
            if key not in seen:
                seen.add(key)
                topics.append(cleaned)
                if len(topics) >= limit:
                    break
    return topics


def sync_academic_document(
    *, course: str, document_id: int | None, text: str, doc_type: str
) -> dict[str, Any]:
    """Parse and persist SyllabusUnit and/or CourseOutcome rows for a course."""
    if not course or doc_type not in ("syllabus", "course_outcomes"):
        return {"units": 0, "outcomes": 0}

    units_parsed = parse_syllabus_units(text) if doc_type == "syllabus" else []
    cos_parsed = extract_course_outcomes(text)

    session = get_session()
    try:
        unit_count = 0
        for unit_num, title, body in units_parsed:
            topics = _extract_unit_topics(body)
            existing = (
                session.query(SyllabusUnit)
                .filter(SyllabusUnit.course == course, SyllabusUnit.unit_number == unit_num)
                .first()
            )
            if existing:
                existing.title = title
                existing.summary = body[:2000]
                existing.topics = topics
                if document_id is not None:
                    existing.document_id = document_id
            else:
                session.add(
                    SyllabusUnit(
                        course=course,
                        document_id=document_id,
                        unit_number=unit_num,
                        title=title,
                        summary=body[:2000],
                        topics=topics,
                    )
                )
            unit_count += 1

        co_count = 0
        for code, desc in cos_parsed:
            existing_co = (
                session.query(CourseOutcome)
                .filter(CourseOutcome.course == course, CourseOutcome.code == code)
                .first()
            )
            if existing_co:
                existing_co.description = desc
                if document_id is not None:
                    existing_co.document_id = document_id
            else:
                session.add(
                    CourseOutcome(
                        course=course,
                        document_id=document_id,
                        code=code,
                        description=desc,
                    )
                )
            co_count += 1

        session.commit()
        return {"units": unit_count, "outcomes": co_count}
    finally:
        session.close()
