"""Document + source-search endpoints."""

from __future__ import annotations

from uuid import uuid4
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile

import scholarai.llm
from scholarai.api import job_service
from scholarai.api.activity_service import record_activity
from scholarai.api.rag_service import serialize_chunks
from scholarai.api.schemas import DocumentOut, DocumentPatch, DocumentUploadOut, JobOut, SourceOut, PaginatedSourcesOut
from scholarai.api.worker_pool import get_pool
from scholarai.config import get_settings
from scholarai.ingest.pipeline import ingest_file, reindex_all
from scholarai.storage import get_session
from scholarai.storage.models import Course, Document, TrashIndex
from scholarai.storage.vectors import delete_document, hybrid_search, search

router = APIRouter(prefix="/api", tags=["documents"])

# Stored file_type -> frontend DocType.
_TYPE_MAP = {"pdf": "pdf", "md": "markdown", "txt": "text", "docx": "docx"}
_SUPPORTED_SUFFIXES = {".pdf", ".md", ".markdown", ".txt", ".text"}


def _serialize(doc: Document, course_name: str) -> DocumentOut:
    return DocumentOut(
        id=str(doc.id),
        title=doc.title,
        type=_TYPE_MAP.get(doc.file_type, "text"),
        course=course_name,
        sizeKb=doc.size_kb,
        pages=doc.pages,
        addedAt=doc.indexed_at.strftime("%Y-%m-%d") if doc.indexed_at else "",
        status=doc.status,
    )


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(course: str | None = None, search: str | None = None) -> list[DocumentOut]:
    session = get_session()
    try:
        q = session.query(Document).filter(Document.is_deleted == False).outerjoin(Course, Document.course_id == Course.id)
        if course and course != "all":
            if course == "unassigned":
                q = q.filter(Document.course_id.is_(None))
            else:
                q = q.filter(Course.name == course)
        if search:
            q = q.filter(Document.title.ilike(f"%{search}%"))
        rows = q.order_by(Document.indexed_at.desc()).all()
        return [_serialize(doc, doc.course.name if doc.course else "") for doc in rows]
    finally:
        session.close()


@router.post("/documents/upload", response_model=DocumentUploadOut, status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    course: str | None = Form(None),
    doc_type: str = Form("study_material"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> DocumentOut:
    course_name = course.strip() if course else None
    if doc_type not in ("study_material", "syllabus", "course_outcomes"):
        raise HTTPException(
            status_code=400,
            detail="doc_type must be 'study_material', 'syllabus', or 'course_outcomes'",
        )

    if idempotency_key:
        try:
            norm_key = job_service.normalize_idempotency_key(idempotency_key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        session = get_session()
        try:
            from scholarai.storage.models import BackgroundJob
            existing_job = (
                session.query(BackgroundJob)
                .filter(BackgroundJob.idempotency_key == norm_key)
                .first()
            )
            if existing_job is not None:
                if existing_job.kind != "ingest":
                    raise HTTPException(
                        status_code=409,
                        detail=f"Idempotency-Key '{norm_key}' already bound to kind '{existing_job.kind}'",
                    )
                existing_doc_id = (existing_job.payload or {}).get("documentId")
                if existing_doc_id is not None:
                    doc_row = session.get(Document, existing_doc_id)
                    if doc_row is not None:
                        return DocumentUploadOut(
                            **_serialize(doc_row, doc_row.course.name if doc_row.course else "").model_dump(),
                            jobId=existing_job.id,
                        )
        finally:
            session.close()

    filename = Path(file.filename or "upload").name
    suffix = Path(filename).suffix.lower()
    if suffix not in _SUPPORTED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Supported: PDF, Markdown, TXT.",
        )

    uploads_dir = get_settings().paths.resolved_data_dir() / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    import uuid
    unique_prefix = uuid.uuid4().hex[:8]
    dest = uploads_dir / f"{unique_prefix}_{filename}"
    dest.write_bytes(await file.read())

    # Create a stub Document row immediately so the frontend can show status.
    session = get_session()
    try:
        from scholarai.storage.models import get_course
        course_obj = get_course(session, course_name)
        if not course_obj and course_name:
            raise HTTPException(status_code=400, detail=f"Course '{course_name}' not found")

        if course_obj:
            existing = (
                session.query(Document)
                .filter(Document.path == str(dest.resolve()), Document.course_id == course_obj.id)
                .first()
            )
        else:
            existing = (
                session.query(Document)
                .filter(Document.path == str(dest.resolve()), Document.course_id.is_(None))
                .first()
            )
        if existing:
            existing.status = "processing"
            existing.error = None
            existing.doc_type = doc_type
            session.commit()
            doc_id = existing.id
            stub_out = _serialize(existing, course_name)
        else:
            size_kb = max(1, round(dest.stat().st_size / 1024))
            doc = Document(
                path=str(dest.resolve()),
                title=Path(filename).stem,
                file_type=suffix.lstrip("."),
                doc_type=doc_type,
                content_hash="",
                size_kb=size_kb,
                pages=0,
                status="processing",
            )
            if course_name:
                doc.course_id = course_obj.id
            session.add(doc)
            session.commit()
            session.refresh(doc)
            doc_id = doc.id
            stub_out = _serialize(doc, course_name or "")
    finally:
        session.close()

    try:
        job_id, created = job_service.create_or_get_job(
            "ingest",
            label=f"Ingesting {filename}",
            payload={
                "documentId": doc_id,
                "path": str(dest.resolve()),
                "course": course_name,
                "docType": doc_type,
            },
            idempotency_key=idempotency_key,
        )
    except job_service.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if created:
        job_service.enqueue_job(job_id)
    return DocumentUploadOut(**stub_out.model_dump(), jobId=job_id)


@router.post("/documents/reindex-all", response_model=JobOut, status_code=202)
def reindex_all_endpoint(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> JobOut:
    if not idempotency_key:
        active = job_service.find_active_job("reindex", scope="all")
        if active is not None:
            return JobOut(**active)

    session = get_session()
    try:
        total = session.query(Document).filter(Document.is_deleted == False).count()
    finally:
        session.close()

    try:
        job_id, created = job_service.create_or_get_job(
            "reindex",
            label=f"Re-embedding all {total} documents",
            payload={"scope": "all", "documentCount": total},
            idempotency_key=idempotency_key,
        )
    except job_service.IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if created:
        job_service.enqueue_job(job_id)
    raw = job_service.get_job(job_id)
    return JobOut(**raw)


def _ingest_job_handler(job_id: str, payload: dict) -> dict | None:
    """Durable ingestion handler — runs inside worker pool with retry + DLQ."""
    doc_id = int(payload["documentId"])
    path = Path(payload["path"])
    course_name = payload.get("course") or ""
    doc_type = payload.get("docType") or "study_material"
    try:
        status = ingest_file(path, course_name, doc_type=doc_type)
        if status == "no-content":
            _set_doc_status(doc_id, "failed", "No extractable text in document")
            raise RuntimeError("No extractable text in document")
        _set_doc_status(doc_id, "indexed")
        record_activity("document", f"Indexed {path.name}", course_name)
        return {"documentId": doc_id, "status": status}
    except Exception as exc:  # noqa: BLE001
        _set_doc_status(doc_id, "failed", str(exc)[:500])
        raise


def _reindex_job_handler(job_id: str, payload: dict) -> dict | None:
    """Durable reindex handler for both reindex-all and course reindex."""
    scope = payload.get("scope", "all")
    if scope == "course":
        course_id = int(payload["courseId"])
        session = get_session()
        try:
            from scholarai.storage.models import Course
            course = session.get(Course, course_id)
            if not course:
                raise RuntimeError(f"Course {course_id} not found")
            doc_paths = [(d.id, d.path, d.title) for d in course.documents if not d.is_deleted]
            course_name = course.name
        finally:
            session.close()
        results: dict[str, str] = {}
        failed = 0
        for _doc_id, path_str, title in doc_paths:
            p = Path(path_str)
            if not p.exists():
                results[title] = "missing"
                failed += 1
                continue
            try:
                results[title] = ingest_file(p, course_name)
            except Exception as exc:  # noqa: BLE001
                results[title] = f"failed: {exc!s:.100}"
                failed += 1
        if failed:
            raise RuntimeError(f"{failed} document(s) failed during reindex")
        return {"results": results}

    results = reindex_all()
    return {"results": results}


def register_document_job_handlers() -> None:
    job_service.register_handler("ingest", _ingest_job_handler)
    job_service.register_handler("reindex", _reindex_job_handler)


def _set_doc_status(doc_id: int, status: str, error: str | None = None) -> None:
    session = get_session()
    try:
        doc = session.get(Document, doc_id)
        if doc:
            doc.status = status
            doc.error = error
            session.commit()
    except Exception:  # noqa: BLE001
        pass
    finally:
        session.close()


@router.delete("/documents/{document_id}", status_code=204)
def delete_document_endpoint(document_id: int) -> None:
    session = get_session()
    try:
        doc = session.get(Document, document_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        doc.is_deleted = True
        doc.deleted_at = datetime.now()
        course_name = doc.course.name if doc.course else None
        ti = TrashIndex(
            id=str(uuid4()),
            artifact_type="document",
            artifact_id=str(doc.id),
            title=doc.title,
            subtitle=doc.file_type,
            course_id=doc.course_id,
            course_name=course_name,
            deleted_at=datetime.now(),
        )
        session.add(ti)
        session.commit()
    finally:
        session.close()


@router.patch("/documents/{document_id}", response_model=DocumentOut)
def update_document_endpoint(document_id: int, patch: DocumentPatch) -> DocumentOut:
    session = get_session()
    try:
        doc = session.get(Document, document_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        
        if patch.title is not None:
            new_title = patch.title.strip()
            if not new_title:
                raise HTTPException(status_code=400, detail="title cannot be empty")
            doc.title = new_title[:512]

        if patch.course is not None:
            course_name = patch.course.strip()
            from scholarai.storage.vectors import update_document_course
            if not course_name or course_name == "unassigned":
                doc.course_id = None
                update_document_course(doc.id, "unassigned")
            else:
                current_course_name = doc.course.name if doc.course else ""
                if course_name != current_course_name:
                    from scholarai.storage.models import get_course
                    course = get_course(session, course_name)
                    if not course:
                        raise HTTPException(status_code=400, detail=f"Course '{course_name}' not found")
                    doc.course_id = course.id
                    update_document_course(doc.id, course.name)
                
        session.commit()
        return _serialize(doc, doc.course.name if doc.course else "")
    finally:
        session.close()


@router.get("/sources/search", response_model=PaginatedSourcesOut)
def search_sources(q: str, course: str | None = None, limit: int = 5, offset: int = 0) -> PaginatedSourcesOut:
    from scholarai.config import get_settings
    query = q.strip()
    if not query:
        return PaginatedSourcesOut(sources=[], total=0)
    emb = scholarai.llm.get_embeddings()
    vector = emb.embed_query(query)
    top_k = max(1, min(limit, 20))
    cfg = get_settings()
    if cfg.retrieval.hybrid_search:
        results, total = hybrid_search(query_text=query, query_vector=vector, top_k=top_k, offset=offset, course=course, return_count=True)
    else:
        results, total = search(vector, top_k=top_k, offset=offset, course=course, return_count=True)
    return PaginatedSourcesOut(
        sources=[SourceOut(**src) for src in serialize_chunks(results)],
        total=total
    )


from fastapi.responses import FileResponse

@router.get("/documents/images/{content_hash}/{filename}")
def get_document_image(content_hash: str, filename: str) -> FileResponse:
    images_dir = get_settings().paths.resolved_data_dir() / "images" / content_hash
    image_path = (images_dir / filename).resolve()
    if not image_path.is_relative_to(images_dir.resolve()):
        raise HTTPException(status_code=400, detail="Invalid path")
    if not image_path.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(image_path)



@router.get("/documents/{document_id}/raw")
def get_document_raw(document_id: int) -> FileResponse:
    session = get_session()
    try:
        doc = session.get(Document, document_id)
        if not doc or not doc.path:
            raise HTTPException(status_code=404, detail="Document not found")
        
        path = Path(doc.path)
        if not path.exists():
            raise HTTPException(status_code=404, detail="File missing from disk")
            
        media_type = "application/pdf" if doc.file_type == "pdf" else "text/plain"
        
        # We can pass inline disposition to allow browsers to view pdfs directly
        return FileResponse(path, media_type=media_type, headers={"Content-Disposition": f'inline; filename="{doc.title}.{doc.file_type}"'})
    finally:
        session.close()
