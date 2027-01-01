"""Global semantic search endpoint.

v1 searches indexed document chunks (vector search). Flashcards/quizzes/etc.
will join in once those are persisted (see persistence task).
"""

from __future__ import annotations

import scholarai.llm
from fastapi import APIRouter, Query

from scholarai.api.rag_service import serialize_chunks
from scholarai.api.schemas import SearchResultOut
from scholarai.storage.vectors import search, hybrid_search

router = APIRouter(prefix="/api", tags=["search"])


@router.get("/search", response_model=list[SearchResultOut])
def global_search(
    q: str, 
    type: str = "all", 
    course: str = "all", 
    topic: str = "all",
    limit: int = 10
) -> list[SearchResultOut]:
    query = q.strip()
    if not query:
        return []

    results: list[SearchResultOut] = []
    
    # Map frontend plural types to backend types if necessary
    type = type.lower()
    if type == "documents": type = "document"
    if type == "flashcards": type = "flashcard"
    if type == "quizzes": type = "quiz"
    if type == "diagrams": type = "diagram"

    from scholarai.storage import get_session
    from scholarai.storage.models import (
        Concept,
        CourseOutcome,
        Deck,
        Diagram,
        Document,
        PYQQuestion,
        SavedQuiz,
        SyllabusUnit,
        Whiteboard,
    )
    session = get_session()

    try:
        if type in ("all", "document"):
            c = course if course != "all" else None
            chunk_hits = []
            try:
                emb = scholarai.llm.get_embeddings()
                vector = emb.embed_query(query)
                chunk_hits = hybrid_search(
                    query, vector, top_k=max(1, min(limit, 20)), course=c
                )
            except Exception:
                chunk_hits = []

            for s in serialize_chunks(chunk_hits):
                results.append(
                    SearchResultOut(
                        id=s["id"],
                        group="Documents",
                        title=s["title"],
                        snippet=s["snippet"],
                        course=s["course"],
                    )
                )

            # Fallback/supplement: SQLite Document title/summary match
            if not chunk_hits:
                q_doc = session.query(Document).filter(
                    Document.is_deleted == False,
                    Document.title.ilike(f"%{query}%") | Document.summary.ilike(f"%{query}%"),
                )
                for d in q_doc.limit(limit).all():
                    d_course = d.course.name if d.course else ""
                    if c and d_course != c:
                        continue
                    results.append(
                        SearchResultOut(
                            id=str(d.id),
                            group="Documents",
                            title=d.title,
                            snippet=(d.summary or d.file_type.upper())[:160],
                            course=d_course,
                        )
                    )

        if type in ("all", "syllabus", "document"):
            q_unit = session.query(SyllabusUnit).filter(
                SyllabusUnit.title.ilike(f"%{query}%") | SyllabusUnit.summary.ilike(f"%{query}%")
            )
            if course != "all":
                q_unit = q_unit.filter(SyllabusUnit.course.ilike(course))
            for u in q_unit.limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=f"unit-{u.id}",
                        group="Syllabus",
                        title=f"Unit {u.unit_number}: {u.title}",
                        snippet=(u.summary or "")[:160],
                        course=u.course,
                    )
                )

            q_co = session.query(CourseOutcome).filter(
                CourseOutcome.code.ilike(f"%{query}%") | CourseOutcome.description.ilike(f"%{query}%")
            )
            if course != "all":
                q_co = q_co.filter(CourseOutcome.course.ilike(course))
            for co in q_co.limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=f"co-{co.id}",
                        group="Outcomes",
                        title=co.code,
                        snippet=co.description[:160],
                        course=co.course,
                    )
                )

        if type in ("all", "pyq"):
            q_pyq = session.query(PYQQuestion).filter(
                PYQQuestion.is_deleted == False,
                PYQQuestion.text.ilike(f"%{query}%") | PYQQuestion.topic.ilike(f"%{query}%"),
            )
            if course != "all":
                q_pyq = q_pyq.filter(PYQQuestion.course.ilike(course))
            for pq in q_pyq.limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=f"pyq-{pq.id}",
                        group="PYQs",
                        title=pq.topic,
                        snippet=pq.text[:160],
                        course=pq.course,
                    )
                )

        if type in ("all", "whiteboards", "whiteboard"):
            q_wb = session.query(Whiteboard).filter(Whiteboard.title.ilike(f"%{query}%"))
            if course != "all": q_wb = q_wb.filter(Whiteboard.course.ilike(course))
            for wb in q_wb.order_by(Whiteboard.last_opened_at.desc()).limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=str(wb.id),
                        group="Whiteboards",
                        title=wb.title,
                        snippet=(wb.course or "Whiteboard"),
                        course=wb.course,
                    )
                )

        if type in ("all", "flashcard"):
            q_deck = session.query(Deck).filter(Deck.name.ilike(f"%{query}%"))
            if course != "all": q_deck = q_deck.filter(Deck.course.ilike(course))
            for deck in q_deck.order_by(Deck.last_opened_at.desc()).limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=str(deck.id),
                        group="Flashcards",
                        title=deck.name,
                        snippet=f"Deck with cards",
                        course=deck.course,
                    )
                )

        if type in ("all", "quiz"):
            q_quiz = session.query(SavedQuiz).filter(SavedQuiz.title.ilike(f"%{query}%"))
            if course != "all": q_quiz = q_quiz.filter(SavedQuiz.course.ilike(course))
            for quiz in q_quiz.order_by(SavedQuiz.created_at.desc()).limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=str(quiz.id),
                        group="Quizzes",
                        title=quiz.title,
                        snippet=f"Difficulty: {quiz.difficulty}",
                        course=quiz.course,
                    )
                )
                
        if type in ("all", "diagram"):
            q_diag = session.query(Diagram).filter(Diagram.title.ilike(f"%{query}%"))
            if course != "all": q_diag = q_diag.filter(Diagram.course.ilike(course))
            for diag in q_diag.order_by(Diagram.last_opened_at.desc()).limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=str(diag.id),
                        group="Diagrams",
                        title=diag.title,
                        snippet=diag.kind,
                        course=diag.course,
                    )
                )

        if type in ("all", "concept"):
            q_concept = session.query(Concept).filter(Concept.name.ilike(f"%{query}%"))
            if course != "all": q_concept = q_concept.filter(Concept.course.ilike(course))
            for concept in q_concept.limit(limit).all():
                results.append(
                    SearchResultOut(
                        id=str(concept.id),
                        group="Concepts",
                        title=concept.name,
                        snippet=concept.summary[:100],
                        course=concept.course,
                    )
                )

    finally:
        session.close()

    # Sort results to have exact matches first, etc if needed, but for now just return them
    return results[:limit*2]
