"""SQLAlchemy ORM models.

YAGNI for MVP: only Course + Document. Chunk text + metadata lives in
LanceDB — the vector store is the source of truth for chunks. Chat
history is kept in-memory until persistence is justified.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import gzip
import json

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, Session
from sqlalchemy.types import TypeDecorator
import re


class CompressedJSON(TypeDecorator):
    """Transparently gzip-compresses dicts to BLOB.

    Stores as SQLite BLOB instead of TEXT — shrinks large Excalidraw scenes
    ~10×. The rest of the code reads/writes plain dicts as usual.
    """

    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return gzip.compress(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return json.loads(gzip.decompress(value).decode("utf-8"))


def get_course(session: Session, name: str | None) -> "Course | None":
    if not name:
        return None

    def is_similar(n1: str, n2: str) -> bool:
        n1, n2 = n1.lower().strip(), n2.lower().strip()
        if n1 == n2: return True
        a1 = "".join(w[0] for w in re.split(r'\W+', n1) if w)
        a2 = "".join(w[0] for w in re.split(r'\W+', n2) if w)
        if (len(a1) > 1 and a1 == n2.replace(" ", "")) or (len(a2) > 1 and a2 == n1.replace(" ", "")):
            return True
        return False

    exact = (
        session.query(Course)
        .filter(Course.is_deleted == False, func.lower(Course.name) == name.lower().strip())
        .first()
    )
    if exact:
        return exact

    for course_id, course_name in (
        session.query(Course.id, Course.name).filter(Course.is_deleted == False).all()
    ):
        if is_similar(name, course_name):
            return session.get(Course, course_id)

    return None

class Base(DeclarativeBase):
    pass


def _uuid4_str() -> str:
    return str(uuid4())


class TrashMixin:
    """Soft-delete mixin for user artifacts participating in the global bin."""
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class TrashIndex(Base):
    """Denormalized index for fast bin listing — cross-artifact trash view."""
    __tablename__ = "trash_index"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid4_str)
    artifact_type: Mapped[str] = mapped_column(String(50), index=True)
    artifact_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(500))
    subtitle: Mapped[str | None] = mapped_column(String(500), nullable=True)
    course_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    course_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


class Course(Base, TrashMixin):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    system_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)

    documents: Mapped[list["Document"]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )


class Document(Base, TrashMixin):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("path", "course_id", name="uq_document_path_course"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)  # pdf, md, txt
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False, default="study_material")  # study_material, syllabus, course_outcomes
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Display metadata surfaced by the HTTP API / frontend.
    size_kb: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="indexed"
    )  # indexed, processing, failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list | None] = mapped_column(JSON, nullable=True)
    topics: Mapped[list | None] = mapped_column(JSON, nullable=True)
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_dimension: Mapped[int | None] = mapped_column(Integer, nullable=True)

    course_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("courses.id"), nullable=True, index=True
    )
    course: Mapped["Course"] = relationship(back_populates="documents")



# ---------------------------------------------------------------------------
# Persistence for generated study artifacts (decks, quizzes, notebooks, KG).
# Nested structures (quiz questions, notebook blocks) are stored as JSON to
# avoid premature normalization.
# ---------------------------------------------------------------------------

class Deck(Base, TrashMixin):
    __tablename__ = "decks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#4f4d7a")
    # Dependency-engine link for exact mastery rollup (null = unlinked).
    concept_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("dep_concepts.id"), nullable=True, index=True
    )
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    cards: Mapped[list["Card"]] = relationship(
        back_populates="deck", cascade="all, delete-orphan"
    )


class Card(Base, TrashMixin):
    __tablename__ = "cards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deck_id: Mapped[int] = mapped_column(Integer, ForeignKey("decks.id"), nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(16), nullable=False, default="basic")
    front: Mapped[str] = mapped_column(Text, nullable=False)
    back: Mapped[str] = mapped_column(Text, nullable=False)
    due: Mapped[str] = mapped_column(String(32), nullable=False, default="Today")
    ease: Mapped[str] = mapped_column(String(16), nullable=False, default="new")
    interval: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sm2_ease: Mapped[float] = mapped_column(Float, nullable=False, default=2.5)

    deck: Mapped["Deck"] = relationship(back_populates="cards")


class SavedQuiz(Base, TrashMixin):
    __tablename__ = "quizzes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="Medium")
    questions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    session_answers: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    session_current_question: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Notebook(Base, TrashMixin):
    __tablename__ = "notebooks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    subtitle: Mapped[str] = mapped_column(Text, nullable=False, default="")
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#4f4d7a")
    blocks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    last_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Diagram(Base, TrashMixin):
    __tablename__ = "diagrams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="Flowchart")
    syntax: Mapped[str] = mapped_column(Text, nullable=False)
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Mindmap(Base, TrashMixin):
    __tablename__ = "mindmaps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Whiteboard(Base, TrashMixin):
    """An interactive Excalidraw canvas — a first-class visual artifact.

    The full Excalidraw scene ({elements, appState, files}) is stored as JSON;
    a rendered SVG/PNG ``thumbnail`` is cached for cards and search results.
    Each save can snapshot a ``WhiteboardRevision`` for version history.
    """

    __tablename__ = "whiteboards"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    scene: Mapped[dict] = mapped_column(CompressedJSON, nullable=False, default=dict)
    thumbnail: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="manual"
    )  # manual|ai|imported|selection
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="saved"
    )  # draft|saved|archived
    # Dependency-engine / knowledge-graph link (null = unlinked).
    concept_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("dep_concepts.id"), nullable=True, index=True
    )
    # Reading-mode region annotation link (null = standalone whiteboard).
    # When ``source == "annotation"`` these tie the board to a PDF region.
    document_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("documents.id"), nullable=True, index=True
    )
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    last_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    revisions: Mapped[list["WhiteboardRevision"]] = relationship(
        back_populates="whiteboard", cascade="all, delete-orphan"
    )


class WhiteboardRevision(Base):
    """A point-in-time snapshot of a whiteboard's scene for version history."""

    __tablename__ = "whiteboard_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    whiteboard_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("whiteboards.id"), nullable=False, index=True
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scene: Mapped[dict] = mapped_column(CompressedJSON, nullable=False, default=dict)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    whiteboard: Mapped["Whiteboard"] = relationship(back_populates="revisions")


class DifferenceTable(Base, TrashMixin):
    __tablename__ = "difference_tables"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SavedRevision(Base, TrashMixin):
    __tablename__ = "revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    topic: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    format: Mapped[str] = mapped_column(String(64), nullable=False, default="notes")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Dependency-engine link for exact mastery rollup (null = unlinked).
    concept_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("dep_concepts.id"), nullable=True, index=True
    )
    quality_score: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Prompt(Base, TrashMixin):
    """A user-customizable system prompt for a generation category.

    Built-in prompts (``built_in=True``) are seeded from the RAG defaults and
    cannot be edited or deleted; users clone or author their own variants.
    Exactly one prompt per category is ``active`` and drives generation.
    """

    __tablename__ = "prompts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Maps to a RAG route: quick_qa|flashcards|quiz|mermaid|mindmap|study_notes
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    style: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    built_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cluster: Mapped[str] = mapped_column(String(16), nullable=False, default="rag")
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    ref_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class ConceptEdge(Base):
    __tablename__ = "concept_edges"
    __table_args__ = (UniqueConstraint("source_id", "target_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    target_id: Mapped[int] = mapped_column(Integer, ForeignKey("concepts.id"), nullable=False, index=True)
    relation: Mapped[str] = mapped_column(String(64), nullable=False, default="related")


# ---------------------------------------------------------------------------
# Concept Dependency Engine — a directed *prerequisite* graph, kept separate
# from the knowledge graph (Concept/ConceptEdge) above. Concepts are upserted
# by (name, course) so their ids stay stable: performance rows (TopicStat,
# Deck, ...) carry a nullable concept_id FK pointing here for exact mastery.
# ---------------------------------------------------------------------------

class DepConcept(Base):
    __tablename__ = "dep_concepts"
    __table_args__ = (
        UniqueConstraint("name", "course", name="uq_dep_concept_name_course"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    definition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="Medium")  # Easy|Medium|Hard
    importance: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)  # 0-1
    est_study_time_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # topological learning depth


class DependencyEdge(Base):
    """A directed prerequisite link: prereq_id must be learned before concept_id."""

    __tablename__ = "dependency_edges"
    __table_args__ = (UniqueConstraint("prereq_id", "concept_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prereq_id: Mapped[int] = mapped_column(Integer, ForeignKey("dep_concepts.id"), nullable=False, index=True)
    concept_id: Mapped[int] = mapped_column(Integer, ForeignKey("dep_concepts.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)


class ReadingState(Base):
    __tablename__ = "reading_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("documents.id"), unique=True, nullable=False, index=True
    )
    highlights: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    bookmarks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class StickyNote(Base):
    """A categorized, region-anchored note attached to a document page.

    Part of the optional "reading-annotations" plugin. Works independently of
    the Excalidraw plugin (drawings are stored separately as Whiteboards).
    """

    __tablename__ = "sticky_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("documents.id"), nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Normalized {x, y, width, height} of the anchor region (null = unanchored).
    bounding_box: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # insight | question | formula | confusing | general
    category: Mapped[str] = mapped_column(
        String(16), nullable=False, default="general"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class QuestionPaper(Base, TrashMixin):
    """An uploaded previous-year question paper (PYQ)."""

    __tablename__ = "question_papers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_document: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    question_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    questions: Mapped[list["PYQQuestion"]] = relationship(
        back_populates="paper", cascade="all, delete-orphan"
    )


class PYQQuestion(Base, TrashMixin):
    """A single question extracted from a question paper."""

    __tablename__ = "pyq_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    paper_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("question_papers.id"), nullable=False, index=True
    )
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str] = mapped_column(String(256), nullable=False, default="General")
    subtopics: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="Medium")  # Easy|Medium|Hard
    # definition|explanation|comparison|advantages|architecture|case_study|numerical|problem_solving|short_answer|long_answer|other
    qtype: Mapped[str] = mapped_column(String(32), nullable=False, default="other")
    marks: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("syllabus_units.id"), nullable=True, index=True
    )
    or_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    declared_co: Mapped[str | None] = mapped_column(String(32), nullable=True)
    declared_bloom: Mapped[str | None] = mapped_column(String(8), nullable=True)
    predicted_bloom: Mapped[str | None] = mapped_column(String(8), nullable=True)
    bloom_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unmapped")
    co_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unmapped")
    syllabus_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unmapped")
    audit_findings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    paper: Mapped["QuestionPaper"] = relationship(back_populates="questions")


class SyllabusUnit(Base):
    """A parsed unit/module from a course syllabus document."""

    __tablename__ = "syllabus_units"
    __table_args__ = (
        UniqueConstraint("course", "unit_number", name="uq_syllabus_unit_course_num"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    document_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("documents.id"), nullable=True, index=True
    )
    unit_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    topics: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CourseOutcome(Base):
    """A course outcome (CO1, CO2, ...) for a course."""

    __tablename__ = "course_outcomes"
    __table_args__ = (
        UniqueConstraint("course", "code", name="uq_co_course_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    document_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("documents.id"), nullable=True, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    target_bloom: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class QuestionCOMapping(Base):
    """Mapping between a PYQQuestion and a CourseOutcome."""

    __tablename__ = "question_co_mappings"
    __table_args__ = (
        UniqueConstraint("question_id", "co_id", "source", name="uq_q_co_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("pyq_questions.id"), nullable=False, index=True
    )
    co_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("course_outcomes.id"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="predicted")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)


class TopicStat(Base):
    """Accumulated per-topic answer accuracy for a course (the feedback loop)."""

    __tablename__ = "topic_stats"
    __table_args__ = (
        UniqueConstraint("course", "topic", name="uq_topic_stat_course_topic"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    topic: Mapped[str] = mapped_column(String(256), nullable=False)
    # Dependency-engine link for exact mastery rollup (null = unlinked).
    concept_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("dep_concepts.id"), nullable=True, index=True
    )
    correct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LearningPackage(Base, TrashMixin):
    """A saved ``/teach`` workspace — a topic's whole mini-course bundled into
    one row. Overview, per-artifact payloads and sources are stored as JSON so
    the entire workspace can be restored without re-generating anything.
    """

    __tablename__ = "learning_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)  # the topic
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    depth: Mapped[str] = mapped_column(String(16), nullable=False, default="standard")  # quick|standard|deep
    # Dependency-engine link for exact mastery rollup (null = unlinked).
    concept_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("dep_concepts.id"), nullable=True, index=True
    )
    # Notebook derived from this Teach session (null = standalone package).
    notebook_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("notebooks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    overview: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {markdown, grounded}
    artifacts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)  # {notes, flashcards, quiz, mindmap, diagram, difference}
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LearningPath(Base, TrashMixin):
    """A saved Learning Path roadmap — a dependency-ordered set of stages and
    concepts inferred from the student's material, stored as one JSON snapshot.
    Per-concept ``status`` lives inside the ``stages`` JSON.
    """

    __tablename__ = "learning_paths"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)  # the topic
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    document: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    overview: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    stages: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sources: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    grounded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ExamSession(Base):
    """Durable exam session — persists generate → submit across process restarts."""

    __tablename__ = "exam_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    topic: Mapped[str] = mapped_column(String(256), nullable=False)
    course: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    questions: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Server-side time enforcement. duration_minutes==0 means untimed.
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Activity(Base):
    """Event log powering the dashboard (study stats, sessions, activity feed)."""

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # ask|flashcard|quiz|document|diagram|exam|note
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    course: Mapped[str] = mapped_column(String(256), nullable=False, default="", index=True)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cards: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ---------------------------------------------------------------------------
# Chat history (cross-session Q&A persistence).
# ---------------------------------------------------------------------------

class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="New chat")
    course: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_sessions.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user|assistant
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sources: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    session: Mapped["ChatSession"] = relationship(back_populates="messages")


# ---------------------------------------------------------------------------
# Durable background jobs (e.g. document ingestion) — survive a reload so the
# UI can poll progress instead of holding it only in request-scoped state.
# ---------------------------------------------------------------------------

class BackgroundJob(Base):
    __tablename__ = "background_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # ingest|reindex|...
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="queued"
    )  # queued|running|done|failed|dead_letter
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True, unique=True, index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    label: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DeadLetterJob(Base):
    __tablename__ = "dead_letter_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    label: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    replayed_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )





# ---------------------------------------------------------------------------
# Retrieval-trace analytics — which chunks consistently show up in weak (low
# confidence / ungrounded) generations, plus manual thumbs-down feedback.
# ---------------------------------------------------------------------------

class ChunkFeedback(Base):
    __tablename__ = "chunk_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query: Mapped[str] = mapped_column(Text, nullable=False, default="")
    chunk_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    similarity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False, default="weak")  # weak|down
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )




class PageOcrCache(Base):
    """Per-page OCR cache keyed on sha256 of the rendered PNG bytes."""

    __tablename__ = "page_ocr_cache"

    image_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    ocr_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EmbeddingCache(Base):
    """LRU cache for frequently embedded queries."""

    __tablename__ = "embedding_cache"

    query_text: Mapped[str] = mapped_column(String(1024), primary_key=True)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
    last_accessed: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), index=True
    )


def get_cached_embedding(session: Session, query: str) -> list[float] | None:
    cache = session.get(EmbeddingCache, query)
    if cache:
        return cache.vector
    return None


# ponytail: evict in batches of 100 instead of every insert; O(n) scan  
# is fine because last_accessed has an index and the batch buffer means  
# we only pay it ~1% of the time.
_BATCH_BUFFER = 100


def set_cached_embedding(session: Session, query: str, vector: list[float], max_size: int = 5000) -> None:
    now = datetime.now(timezone.utc)
    cache = session.get(EmbeddingCache, query)
    if cache:
        cache.vector = vector
        cache.last_accessed = now
    else:
        cache = EmbeddingCache(query_text=query, vector=vector, last_accessed=now)
        session.add(cache)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        cache = session.get(EmbeddingCache, query)
        if cache:
            cache.vector = vector
            cache.last_accessed = now
            session.commit()

    count = session.query(EmbeddingCache).count()
    if count > max_size + _BATCH_BUFFER:
        oldest_keys = [
            row[0]
            for row in session.query(EmbeddingCache.query_text)
            .order_by(EmbeddingCache.last_accessed.asc())
            .limit(count - max_size)
            .all()
        ]
        if oldest_keys:
            session.query(EmbeddingCache).filter(
                EmbeddingCache.query_text.in_(oldest_keys)
            ).delete(synchronize_session=False)
            session.commit()


from sqlalchemy import event, text


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@event.listens_for(Document, 'after_delete')
def _cascade_delete_chat_messages(mapper, connection, target):
    """Cascade delete ChatMessages when Document is deleted."""
    doc_pattern = f"%{target.id}%"
    params: dict[str, object] = {"p_doc": doc_pattern}
    where_clause = "sources LIKE :p_doc ESCAPE '\\'"
    if target.title:
        params["p_title"] = f"%{_escape_like(target.title)}%"
        where_clause = f"({where_clause} OR sources LIKE :p_title ESCAPE '\\')"

    rows = connection.execute(
        text(f"SELECT id, sources FROM chat_messages WHERE sources IS NOT NULL AND {where_clause}"),
        params,
    ).fetchall()

    to_delete: list[int] = []
    for msg_id, raw_sources in rows:
        try:
            sources = json.loads(raw_sources) if isinstance(raw_sources, str) else raw_sources
        except (ValueError, TypeError):
            continue
        if not isinstance(sources, list):
            continue
        for item in sources:
            if not isinstance(item, dict):
                continue
            doc_id = item.get("document_id")
            if doc_id is not None and (doc_id == target.id or str(doc_id) == str(target.id)):
                to_delete.append(msg_id)
                break
            if target.title and item.get("title") == target.title:
                to_delete.append(msg_id)
                break

    if to_delete:
        connection.execute(ChatMessage.__table__.delete().where(ChatMessage.id.in_(to_delete)))


class PluginState(Base):
    __tablename__ = "plugin_states"

    plugin_id: Mapped[str] = mapped_column(String, primary_key=True)
    installed: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    installed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ProviderConfig(Base):
    """Stores connection state and encrypted API key per cloud provider."""

    __tablename__ = "provider_configs"

    provider_id: Mapped[str] = mapped_column(String, primary_key=True)
    api_key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    base_url: Mapped[str | None] = mapped_column(String, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    connected: Mapped[bool] = mapped_column(Boolean, default=False)
    default_model: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class UsageRecord(Base):
    """One row per LLM call — tracks tokens and estimated cost."""

    __tablename__ = "usage_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_id: Mapped[str] = mapped_column(String, index=True)
    task: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)

