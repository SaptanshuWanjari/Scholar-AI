"""Generator node — produce a grounded answer with citations.

Route-aware: picks the correct system prompt based on state["route"].
"""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from scholarai.llm import get_llm
from scholarai.rag.prompts import (
    DATA_QA_SYSTEM,
    DIFFERENCES_SYSTEM,
    FLASHCARDS_SYSTEM,
    GENERATOR_SYSTEM,
    LEARNING_PATH_SYSTEM,
    MERMAID_SYSTEM,
    MINDMAP_SYSTEM,
    PLANTUML_SYSTEM,
    QUIZ_SYSTEM,
    STUDY_NOTES_SYSTEM,
)
from scholarai.rag.state import GraphState

# Map route → system prompt. Anything not listed falls back to GENERATOR_SYSTEM.
_ROUTE_PROMPTS: dict[str, str] = {
    "quick_qa": GENERATOR_SYSTEM,
    "deep_analysis": GENERATOR_SYSTEM,
    "flashcards": FLASHCARDS_SYSTEM,
    "quiz": QUIZ_SYSTEM,
    "mermaid": MERMAID_SYSTEM,
    "mindmap": MINDMAP_SYSTEM,
    "study_notes": STUDY_NOTES_SYSTEM,
    "differences": DIFFERENCES_SYSTEM,
    "learning_path": LEARNING_PATH_SYSTEM,
    "data_qa": DATA_QA_SYSTEM,
    "plantuml": PLANTUML_SYSTEM,
}

_SOCRATIC_PREFIX = (
    "You are a Socratic tutor. Do NOT give the direct answer. "
    "Instead, guide the student step-by-step using probing questions and short hints. "
    "Only reveal the answer if the user explicitly says they are stuck or asks you to. "
    "Acknowledge what the student says before asking the next guiding question.\n\n"
)


def _active_prompt_body(category: str | None) -> str | None:
    """Return the active user-customized prompt body for *category*, or None."""
    if not category:
        return None
    try:
        from scholarai.storage import get_session
        from scholarai.storage.models import Prompt

        session = get_session()
        try:
            row = (
                session.query(Prompt)
                .filter(Prompt.category == category, Prompt.active.is_(True))
                .first()
            )
            return row.body if row else None
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — never let prompt lookup break generation
        return None


def _lookup_concepts(query: str, course: str | None = None) -> str:
    """Return formatted concept definitions for any KG concepts mentioned in query.

    Case-insensitive substring match against Concept.name. Returns empty string
    if no concepts match, the KG is empty, or there's nothing to enrich with.
    Capped at 5 concepts to keep context lean.
    """
    if not query:
        return ""

    from scholarai.storage import get_session
    from scholarai.storage.models import Concept, ConceptEdge

    session = get_session()
    try:
        q = session.query(Concept)
        if course:
            q = q.filter(Concept.course == course)
        concepts = q.all()
        if not concepts:
            return ""

        query_lower = query.lower()
        matched: list[Concept] = []
        for c in concepts:
            if c.name.lower() in query_lower:
                matched.append(c)
                if len(matched) >= 5:
                    break

        if not matched:
            return ""

        matched_ids = {c.id for c in matched}
        edges = (
            session.query(ConceptEdge)
            .filter(
                ConceptEdge.source_id.in_(matched_ids)
                | ConceptEdge.target_id.in_(matched_ids)
            )
            .all()
        )
        all_ids = matched_ids | {e.source_id for e in edges} | {e.target_id for e in edges}
        name_map = {c.id: c.name for c in session.query(Concept).filter(Concept.id.in_(all_ids)).all()}

        related_by_id: dict[int, list[str]] = {cid: [] for cid in matched_ids}
        for e in edges:
            if e.source_id in matched_ids:
                peer = name_map.get(e.target_id)
                if peer:
                    related_by_id[e.source_id].append(peer)
            if e.target_id in matched_ids:
                peer = name_map.get(e.source_id)
                if peer:
                    related_by_id[e.target_id].append(peer)

        parts = []
        for c in matched:
            definition = c.definition or c.description or ""
            related = related_by_id.get(c.id, [])
            line = f"• **{c.name}**"
            if definition:
                line += f": {definition}"
            if related:
                seen: list[str] = []
                uniq = [r for r in related if not (r in seen or seen.append(r))]
                line += f"\n  Related: {', '.join(uniq[:8])}"
            parts.append(line)

        return "\n\n".join(parts)
    finally:
        session.close()


def _build_generation_prompt(state: GraphState, socratic: bool = False) -> list:
    """Assemble LangChain messages statically pinned for KV cache."""
    route = state.get("route", "quick_qa")
    history = state.get("chat_history", [])

    first_assistant = next((m for m in history if m["role"] == "assistant"), None)
    if first_assistant and first_assistant.get("sources"):
        chunks = first_assistant["sources"]
    else:
        chunks = state.get("retrieved", [])

    context_parts: list[str] = []
    citations: list[str] = []
    seen: set[str] = set()
    for ch in chunks:
        st = ch.get("source_type", "text") or ch.get("sourceType", "text")
        title = ch.get("title", "Untitled")
        page = ch.get("page", 0)
        text = ch.get("text", "")
        if not text and ch.get("snippet"):
            text = ch.get("snippet")

        kind = "" if st in ("text", None) else f", {st}"
        context_parts.append(f"[Source: {title}, p.{page}{kind}]\n{text}")
        cite = f"[{title}, p.{page}]"
        if cite not in seen:
            seen.add(cite)
            citations.append(cite)

    context = "\n\n---\n\n".join(context_parts)

    course_name = state.get("course")
    custom_system_prompt = ""
    if course_name:
        from scholarai.storage import get_session
        from scholarai.storage.models import get_course

        session = get_session()
        try:
            course_obj = get_course(session, course_name)
            if course_obj and course_obj.system_prompt:
                custom_system_prompt = course_obj.system_prompt + "\n\n"
        finally:
            session.close()

    system = _active_prompt_body(route) or _ROUTE_PROMPTS.get(route, GENERATOR_SYSTEM)
    if custom_system_prompt:
        system = custom_system_prompt + system

    if socratic:
        system = _SOCRATIC_PREFIX + system

    system += f"\n\nContext from your uploaded materials:\n{context}"

    concepts_context = _lookup_concepts(state.get("query", ""), state.get("course"))
    if concepts_context:
        system += f"\n\nKnowledge Graph Concepts:\n{concepts_context}"

    messages = [SystemMessage(content=system)]

    for msg in history:
        if msg["role"] == "user":
            messages.append(HumanMessage(content=msg["content"]))
        elif msg["role"] == "assistant":
            messages.append(AIMessage(content=msg["content"]))

    user_query = f"Available sources: {', '.join(citations)}\n\nStudent's question: {state['query']}\n\nAnswer:"
    messages.append(HumanMessage(content=user_query))
    return messages


def generate(state: GraphState) -> GraphState:
    route = state.get("route", "quick_qa")

    llm = get_llm(route)
    messages = _build_generation_prompt(state, socratic=state.get("socratic", False))

    response = llm.invoke(messages)
    # response is an AIMessage; .content is str.
    answer: str = response.content if hasattr(response, "content") else str(response)
    state["answer"] = answer.strip()
    return state
