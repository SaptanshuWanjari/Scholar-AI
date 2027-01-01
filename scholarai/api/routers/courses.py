"""Course endpoints."""

from __future__ import annotations

from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, Header, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from scholarai.api import job_service
from scholarai.api.rag_service import course_code, course_color, run_ask
from scholarai.api.schemas import (
    ArtifactItem,
    CourseCreate,
    CourseOutcomeIn,
    CourseOutcomeOut,
    CourseOut,
    CourseStats,
    JobOut,
    PackageMeta,
    SyllabusUnitOut,
)
from scholarai.storage import get_session
from scholarai.storage.models import (
    Course, CourseOutcome, Deck, Card, SavedQuiz, Notebook, Diagram, Mindmap,
    DifferenceTable, SavedRevision, LearningPackage, SyllabusUnit, Whiteboard, TrashIndex,
)

router = APIRouter(prefix="/api/courses", tags=["courses"])


def _serialize(course: Course) -> CourseOut:
    return CourseOut(
        id=str(course.id),
        name=course.name,
        code=course_code(course.name),
        color=course_color(course.id),
        documents=len(course.documents),
        flashcards=0,
        progress=0,
        systemPrompt=course.system_prompt,
    )


@router.get("", response_model=list[CourseOut])
def list_courses() -> list[CourseOut]:
    session = get_session()
    try:
        rows = session.query(Course).filter(Course.is_deleted == False).order_by(Course.name).all()
        return [_serialize(c) for c in rows]
    finally:
        session.close()


@router.post("", response_model=CourseOut, status_code=201)
def create_course(payload: CourseCreate) -> CourseOut:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Course name is required")
    session = get_session()
    try:
        from scholarai.storage.models import get_course, Course
        from sqlalchemy.exc import IntegrityError
        course = get_course(session, name)
        if not course:
            course = Course(name=name, system_prompt=payload.systemPrompt)
            session.add(course)
            try:
                session.commit()
                session.refresh(course)
            except IntegrityError:
                session.rollback()
                course = get_course(session, name)
        return _serialize(course)
    finally:
        session.close()

@router.put("/{course_id}", response_model=CourseOut)
def update_course(course_id: int, payload: CourseCreate) -> CourseOut:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Course name is required")
    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        existing = session.query(Course).filter(Course.name == name).first()
        if existing and existing.id != course_id:
            raise HTTPException(status_code=400, detail="Course with this name already exists")
        course.name = name
        if payload.systemPrompt is not None:
            course.system_prompt = payload.systemPrompt
        session.commit()
        session.refresh(course)
        return _serialize(course)
    finally:
        session.close()

@router.delete("/{course_id}", status_code=204)
def delete_course(course_id: int) -> None:
    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        course.is_deleted = True
        course.deleted_at = datetime.now(timezone.utc)
        ti = TrashIndex(
            id=str(uuid4()),
            artifact_type="course",
            artifact_id=str(course.id),
            title=course.name,
            subtitle=f"{len(course.documents)} documents",
            course_name=course.name,
            deleted_at=datetime.now(timezone.utc),
        )
        session.add(ti)
        session.commit()
    finally:
        session.close()


@router.get("/{course_id}/stats", response_model=CourseStats)
def get_course_stats(course_id: int) -> CourseStats:
    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        cname = course.name

        docs = course.documents
        doc_count = len(docs)

        from sqlalchemy import func
        flashcard_count = session.query(func.count(Card.id))\
            .join(Deck, Card.deck_id == Deck.id)\
            .filter(Deck.course == cname)\
            .scalar() or 0
        decks = session.query(Deck).filter(Deck.course == cname).all()
        quiz_count = session.query(SavedQuiz).filter(SavedQuiz.course == cname).count()
        notebook_count = session.query(Notebook).filter(Notebook.course == cname).count()
        diagram_count = session.query(Diagram).filter(Diagram.course == cname).count()
        mindmap_count = session.query(Mindmap).filter(Mindmap.course == cname).count()
        whiteboard_count = session.query(Whiteboard).filter(Whiteboard.course == cname).count()
        diff_count = session.query(DifferenceTable).filter(DifferenceTable.course == cname).count()
        revision_count = session.query(SavedRevision).filter(SavedRevision.course == cname).count()

        try:
            from scholarai.storage.models import DepConcept
            concept_count = session.query(DepConcept).filter(DepConcept.course == cname).count()
        except Exception:
            concept_count = 0

        total_artifacts = (
            len(decks) + quiz_count + notebook_count +
            diagram_count + mindmap_count + whiteboard_count + diff_count + revision_count
        )

        # Compute last_updated from all document indexed_at timestamps
        last_updated = None
        for doc in docs:
            ts = doc.indexed_at.isoformat() if doc.indexed_at else None
            if ts and (last_updated is None or ts > last_updated):
                last_updated = ts

        return CourseStats(
            documents=doc_count,
            flashcards=flashcard_count,
            quizzes=quiz_count,
            notebooks=notebook_count,
            diagrams=diagram_count,
            mindmaps=mindmap_count,
            whiteboards=whiteboard_count,
            difference_tables=diff_count,
            revisions=revision_count,
            concepts=concept_count,
            total_artifacts=total_artifacts,
            last_updated=last_updated,
        )
    finally:
        session.close()


@router.get("/{course_id}/artifacts", response_model=list[ArtifactItem])
def get_course_artifacts(
    course_id: int,
    type: str | None = Query(default=None),
) -> list[ArtifactItem]:
    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        cname = course.name
        items: list[ArtifactItem] = []

        if type is None or type == "deck":
            for d in session.query(Deck).filter(Deck.course == cname).all():
                items.append(ArtifactItem(
                    id=str(d.id), title=d.name, type="deck",
                    created_at=d.created_at.isoformat() if d.created_at else "",
                ))

        if type is None or type == "quiz":
            for q in session.query(SavedQuiz).filter(SavedQuiz.course == cname).all():
                items.append(ArtifactItem(
                    id=str(q.id), title=q.title, type="quiz",
                    created_at=q.created_at.isoformat() if q.created_at else "",
                ))

        if type is None or type == "notebook":
            for n in session.query(Notebook).filter(Notebook.course == cname).all():
                items.append(ArtifactItem(
                    id=str(n.id), title=n.title, type="notebook",
                    created_at=n.updated_at.isoformat() if n.updated_at else "",
                ))

        if type is None or type == "diagram":
            for d in session.query(Diagram).filter(Diagram.course == cname).all():
                items.append(ArtifactItem(
                    id=str(d.id), title=d.title, type="diagram",
                    created_at=d.created_at.isoformat() if d.created_at else "",
                ))

        if type is None or type == "mindmap":
            for m in session.query(Mindmap).filter(Mindmap.course == cname).all():
                items.append(ArtifactItem(
                    id=str(m.id), title=m.title, type="mindmap",
                    created_at=m.created_at.isoformat() if m.created_at else "",
                ))

        if type is None or type == "whiteboard":
            for w in session.query(Whiteboard).filter(Whiteboard.course == cname).all():
                items.append(ArtifactItem(
                    id=str(w.id), title=w.title, type="whiteboard",
                    created_at=w.created_at.isoformat() if w.created_at else "",
                ))

        if type is None or type == "difference_table":
            for dt in session.query(DifferenceTable).filter(DifferenceTable.course == cname).all():
                items.append(ArtifactItem(
                    id=str(dt.id), title=dt.title, type="difference_table",
                    created_at=dt.created_at.isoformat() if dt.created_at else "",
                ))

        if type is None or type == "revision":
            for r in session.query(SavedRevision).filter(SavedRevision.course == cname).all():
                items.append(ArtifactItem(
                    id=str(r.id), title=r.title, type="revision",
                    created_at=r.created_at.isoformat() if r.created_at else "",
                ))

        if type is None or type == "learning_path":
            from scholarai.storage.models import LearningPath
            for lp in session.query(LearningPath).filter(LearningPath.course == cname).all():
                items.append(ArtifactItem(
                    id=str(lp.id), title=lp.title, type="learning_path",
                    created_at=lp.created_at.isoformat() if lp.created_at else "",
                ))

        items.sort(key=lambda x: x.created_at, reverse=True)
        return items
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Rebuild course index
# ---------------------------------------------------------------------------

@router.post("/{course_id}/reindex", response_model=JobOut, status_code=202)
def reindex_course(
    course_id: int,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JobOut:
    if not idempotency_key:
        active = job_service.find_active_job("reindex", scope="course", course_id=course_id)
        if active is not None:
            return JobOut(**active)

    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        doc_count = sum(1 for d in course.documents if not d.is_deleted)
        cname = course.name
    finally:
        session.close()

    try:
        job_id, created = job_service.create_or_get_job(
            "reindex",
            label=f"Rebuilding index for {cname} ({doc_count} documents)",
            payload={
                "scope": "course",
                "courseId": course_id,
                "courseName": cname,
                "documentCount": doc_count,
            },
            idempotency_key=idempotency_key,
        )
    except job_service.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if created:
        job_service.enqueue_job(job_id)

    raw = job_service.get_job(job_id)
    return JobOut(**raw)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Generate course package
# ---------------------------------------------------------------------------

@router.post("/{course_id}/package", response_model=PackageMeta)
async def generate_course_package(course_id: int) -> PackageMeta:
    session = get_session()
    try:
        course = session.get(Course, course_id)
        if not course:
            raise HTTPException(status_code=404, detail="Course not found")
        cname = course.name
    finally:
        session.close()

    query = (
        f"Generate a comprehensive study overview for the course: {cname}. "
        "Include these sections with '## ' headings: "
        "Course Summary, Key Topics, Core Concepts, Learning Objectives, "
        "Study Tips, Exam Focus Areas."
    )
    result = await run_in_threadpool(run_ask, query, cname, None, "study_notes", cname)

    session = get_session()
    try:
        pkg = LearningPackage(
            title=f"{cname} — Course Overview",
            course=cname,
            depth="standard",
            overview={"markdown": result["content"], "grounded": result["grounded"]},
            artifacts={},
            sources=result.get("sources", []),
        )
        session.add(pkg)
        session.commit()
        session.refresh(pkg)
        from scholarai.api.schemas import PackageMeta as _PackageMeta
        arts = pkg.artifacts or {}
        count = sum(1 for v in arts.values() if v) + (1 if pkg.overview else 0)
        return _PackageMeta(
            id=str(pkg.id),
            title=pkg.title,
            course=pkg.course,
            depth=pkg.depth,
            artifactCount=count,
            createdAt=pkg.created_at.isoformat(),
        )
    finally:
        session.close()


@router.post("/{course_name}/syllabus/upload", status_code=201)
async def upload_course_syllabus(
    course_name: str,
    file: UploadFile = File(...),
) -> dict:
    """Upload a syllabus file, extract SyllabusUnits + embedded CourseOutcomes via Rust."""
    from scholarai.config import get_settings
    from scholarai.ingest.academic import sync_academic_document
    from scholarai.ingest.loaders import load_document
    import hashlib

    cname = course_name.strip()
    if not cname:
        raise HTTPException(status_code=400, detail="course_name is required")

    filename = Path(file.filename or "syllabus.txt").name
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".md", ".markdown", ".txt", ".text"}:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{suffix}'")

    uploads_dir = get_settings().paths.resolved_data_dir() / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    dest = uploads_dir / f"{uuid4().hex[:8]}_{filename}"
    raw = await file.read()
    dest.write_bytes(raw)

    content_hash = hashlib.sha256(raw).hexdigest()
    pages, _ = await run_in_threadpool(load_document, dest, content_hash)
    full_text = "\n\n".join(p.text for p in pages)
    counts = await run_in_threadpool(
        sync_academic_document,
        course=cname,
        document_id=None,
        text=full_text,
        doc_type="syllabus",
    )
    return {"course": cname, "filename": filename, **counts}


@router.get("/{course_name}/syllabus", response_model=list[SyllabusUnitOut])
def list_syllabus_units(course_name: str) -> list[SyllabusUnitOut]:
    session = get_session()
    try:
        rows = (
            session.query(SyllabusUnit)
            .filter(SyllabusUnit.course == course_name)
            .order_by(SyllabusUnit.unit_number)
            .all()
        )
        return [
            SyllabusUnitOut(
                id=u.id,
                course=u.course,
                unitNumber=u.unit_number,
                title=u.title,
                summary=u.summary,
                topics=u.topics or [],
            )
            for u in rows
        ]
    finally:
        session.close()


@router.get("/{course_name}/outcomes", response_model=list[CourseOutcomeOut])
def list_course_outcomes(course_name: str) -> list[CourseOutcomeOut]:
    session = get_session()
    try:
        rows = (
            session.query(CourseOutcome)
            .filter(CourseOutcome.course == course_name)
            .order_by(CourseOutcome.code)
            .all()
        )
        return [
            CourseOutcomeOut(
                id=c.id,
                course=c.course,
                code=c.code,
                description=c.description,
                targetBloom=c.target_bloom,
            )
            for c in rows
        ]
    finally:
        session.close()


@router.put("/{course_name}/outcomes", response_model=list[CourseOutcomeOut])
def upsert_course_outcomes(
    course_name: str, outcomes: list[CourseOutcomeIn]
) -> list[CourseOutcomeOut]:
    session = get_session()
    try:
        out: list[CourseOutcomeOut] = []
        for item in outcomes:
            code = item.code.strip().upper()
            if not code:
                continue
            existing = (
                session.query(CourseOutcome)
                .filter(CourseOutcome.course == course_name, CourseOutcome.code == code)
                .first()
            )
            if existing:
                existing.description = item.description.strip()
                existing.target_bloom = item.targetBloom
                row = existing
            else:
                row = CourseOutcome(
                    course=course_name,
                    code=code,
                    description=item.description.strip(),
                    target_bloom=item.targetBloom,
                )
                session.add(row)
            session.flush()
            out.append(
                CourseOutcomeOut(
                    id=row.id,
                    course=row.course,
                    code=row.code,
                    description=row.description,
                    targetBloom=row.target_bloom,
                )
            )
        session.commit()
        return out
    finally:
        session.close()
