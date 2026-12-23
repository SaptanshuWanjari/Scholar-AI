"""Service layer bridging the HTTP API and the existing RAG pipeline.

Reuses the LangGraph app (``get_rag_app``) for one-shot answers and the
individual nodes (``retrieve``/``verify``) plus a direct LLM stream for
token-by-token streaming. Also keeps the most recent retrieval trace in
memory so the frontend's Trace panel can inspect it.
"""

from __future__ import annotations

import threading
from typing import Any, Iterator

from langchain_core.messages import HumanMessage, SystemMessage

from scholarai.config import get_settings
from scholarai.llm import get_llm
from scholarai.rag.graph import get_rag_app, get_retrieval_app
from scholarai.rag.nodes.data_analyzer import analyze_data
from scholarai.rag.nodes.generator import _build_generation_prompt
from scholarai.rag.prompts import FALLBACK_SYSTEM
from scholarai.rag.state import GraphState

# A small, stable palette so each course gets a consistent accent colour.
_PALETTE = ["#4f4d7a", "#3f6b6f", "#3f7a4e", "#a3771f", "#6b3f6f", "#3f5a7a"]

# Most recent retrieval, surfaced by GET /api/trace/last.
# ponytail: global trace, per-request ContextVar if multi-user accuracy matters
_last_trace: dict[str, Any] = {}
_last_trace_lock = threading.Lock()

# ponytail: global semaphore, per-request fair queue if throughput matters
_llm_semaphore = threading.BoundedSemaphore(5)


def course_code(name: str) -> str:
    """Derive a short course code (e.g. 'Machine Learning' -> 'ML')."""
    words = [w for w in name.split() if w]
    if not words:
        return "??"
    if len(words) == 1:
        return words[0][:2].upper()
    return "".join(w[0] for w in words[:3]).upper()


def course_color(course_id: int) -> str:
    return _PALETTE[course_id % len(_PALETTE)]


def _similarity(distance: float | None) -> float:
    """Map LanceDB cosine distance (lower = closer) to a 0..1 similarity."""
    if distance is None:
        return 0.5
    return round(max(0.0, min(1.0, 1.0 - distance)), 4)


def serialize_chunks(retrieved: list[dict]) -> list[dict]:
    """Turn raw LanceDB rows into Source dicts for the frontend."""
    sources: list[dict] = []
    for ch in retrieved:
        text = ch.get("text", "")
        snippet = text.strip().replace("\n", " ")
        if len(snippet) > 320:
            snippet = snippet[:317] + "…"
        sources.append(
            {
                "id": str(ch.get("id", "")),
                "title": ch.get("title", "Untitled"),
                "page": int(ch.get("page") or 0),
                "course": ch.get("course", ""),
                "snippet": snippet,
                "similarity": _similarity(ch.get("_distance")),
                "sourceType": ch.get("source_type", "text") or "text",
                "imageUrl": ch.get("image_url", "") or "",
                "text": text,
            }
        )
    return sources


def _confidence(retrieved: list[dict], grounded: bool) -> float | None:
    if not retrieved or not grounded:
        return None
    return max(_similarity(ch.get("_distance")) for ch in retrieved)


def _record_trace(query: str, route: str | None, retrieved: list[dict], grounded: bool, traces: list | None = None) -> None:
    s = get_settings()
    sims = [_similarity(ch.get("_distance")) for ch in retrieved]
    chunks = [
        {
            "id": str(ch.get("id", ""))[:12] or f"chk_{i}",
            "source": ch.get("title", "Untitled"),
            "page": int(ch.get("page") or 0),
            "similarity": _similarity(ch.get("_distance")),
            "tokens": max(1, len(ch.get("text", "")) // 4),
            "text": ch.get("text", ""),
        }
        for i, ch in enumerate(retrieved)
    ]
    with _last_trace_lock:
        _last_trace.clear()
        _last_trace.update(
            {
                "query": query,
                "route": route,
                "grounded": grounded,
                "embeddingModel": s.models.embedding,
                "vectorStore": "LanceDB",
                "topK": s.retrieval.top_k,
                "documents": len({ch.get("document_id") for ch in retrieved}),
                "retrievedChunks": len(retrieved),
                "avgSimilarity": round(sum(sims) / len(sims), 4) if sims else 0.0,
                "chunks": chunks,
            }
        )
        if traces:
            _last_trace["multiHop"] = traces


def get_last_trace() -> dict[str, Any]:
    with _last_trace_lock:
        return dict(_last_trace)


_STRICT_NOT_FOUND = (
    "I couldn't find sufficient information in your ingested documents to answer this question. "
    "Try switching to AI Fallback mode if you want the model to use its own knowledge."
)


def run_ask(
    question: str,
    course: str | None = None,
    document: str | None = None,
    route: str | None = None,
    search_query: str | None = None,
    rag_mode: str = "fallback",
    socratic: bool = False,
    session_id: str | None = None,
    highlights_only: bool = False,
) -> dict:
    """One-shot RAG answer. Returns answer, sources, confidence, grounded, route."""
    doc_id = int(document) if document and document.isdigit() else None
    state: GraphState = {"query": question, "course": course, "document_id": doc_id}
    if session_id:
        state["session_id"] = session_id
        from scholarai.api.chat_service import get_session_detail
        detail = get_session_detail(session_id)
        if detail and detail.get("messages"):
            state["chat_history"] = detail["messages"]
            
    if route:
        state["route"] = route
    if search_query:
        state["search_query"] = search_query
    if socratic:
        state["socratic"] = True
    if highlights_only:
        state["highlights_only"] = True

    result = get_rag_app().invoke(state)

    retrieved = result.get("retrieved", []) or []
    grounded = bool(result.get("grounded", False))
    used_route = result.get("route", route)
    _record_trace(question, used_route, retrieved, grounded, traces=result.get("traces"))
    confidence = _confidence(retrieved, grounded)
    from scholarai.api import trace_service
    trace_service.log_weak_generation(question, retrieved, grounded, confidence)

    # Strict mode: refuse to answer if not grounded in documents.
    if rag_mode == "strict" and not grounded:
        return {
            "content": _STRICT_NOT_FOUND,
            "sources": [],
            "retrieved": [],
            "confidence": None,
            "grounded": False,
            "route": used_route,
        }

    content = result.get("answer", "(no answer)")

    # Fallback mode: generator returns NOT_GROUNDED when grounded=False.
    # Call the LLM directly so it can answer from its own knowledge.
    if rag_mode == "fallback" and not grounded:
        llm = get_llm(used_route or "quick_qa")
        fallback_msgs = [
            SystemMessage(content=FALLBACK_SYSTEM),
            HumanMessage(content=question),
        ]
        with _llm_semaphore:
            response = llm.invoke(fallback_msgs)
        content = response.content if hasattr(response, "content") else str(response)

    return {
        "content": content,
        "sources": serialize_chunks(retrieved),
        "retrieved": retrieved,  # raw chunks (text/_distance/document_id) for quality scoring
        "confidence": _confidence(retrieved, grounded),
        "grounded": grounded,
        "route": used_route,
    }


def stream_ask(
    question: str,
    course: str | None = None,
    document: str | None = None,
    route: str | None = None,
    search_query: str | None = None,
    rag_mode: str = "fallback",
    socratic: bool = False,
    session_id: str | None = None,
    highlights_only: bool = False,
) -> Iterator[dict]:
    """Yield streaming events for the Ask endpoint.

    Event dicts:
      {"type": "token", "value": str}
      {"type": "done", "sources": [...], "confidence": float|None, "grounded": bool, "route": str}
    """
    doc_id = int(document) if document and document.isdigit() else None
    state: GraphState = {"query": question, "course": course, "document_id": doc_id}
    if session_id:
        state["session_id"] = session_id
        from scholarai.api.chat_service import get_session_detail
        detail = get_session_detail(session_id)
        if detail and detail.get("messages"):
            state["chat_history"] = detail["messages"]

    if route:
        state["route"] = route
    if search_query:
        state["search_query"] = search_query
    if socratic:
        state["socratic"] = True
    if highlights_only:
        state["highlights_only"] = True

    # Run the same pre-generation graph as get_rag_app() (router → decompose → CRAG loop).
    state = get_retrieval_app().invoke(state)

    retrieved = state.get("retrieved", []) or []
    grounded = bool(state.get("grounded", False))
    used_route = state.get("route", route)
    _record_trace(question, used_route, retrieved, grounded, traces=state.get("traces"))

    sources = serialize_chunks(retrieved)
    confidence = _confidence(retrieved, grounded)
    from scholarai.api import trace_service
    trace_service.log_weak_generation(question, retrieved, grounded, confidence)

    if not grounded:
        if rag_mode == "strict":
            yield {"type": "token", "value": _STRICT_NOT_FOUND}
            yield {
                "type": "done",
                "sources": [],
                "retrieved": retrieved,
                "confidence": None,
                "grounded": False,
                "route": used_route,
            }
            return
        # Fallback mode: answer from the model's own knowledge.
        llm = get_llm(used_route or "quick_qa")
        fallback_msgs = [
            SystemMessage(content=FALLBACK_SYSTEM),
            HumanMessage(content=question),
        ]
        with _llm_semaphore:
            for chunk in llm.stream(fallback_msgs):
                piece = getattr(chunk, "content", "") or ""
                if piece:
                    yield {"type": "token", "value": piece}
        yield {
            "type": "done",
            "sources": [],
            "retrieved": retrieved,
            "confidence": None,
            "grounded": False,
            "route": used_route,
        }
        return

    if used_route == "data_qa":
        state = analyze_data(state)
        answer = state.get("answer", "")
        if answer:
            yield {"type": "token", "value": answer}
    else:
        messages = _build_generation_prompt(state, socratic=socratic)
        llm = get_llm(used_route or "quick_qa")
        with _llm_semaphore:
            for chunk in llm.stream(messages):
                piece = getattr(chunk, "content", "") or ""
                if piece:
                    yield {"type": "token", "value": piece}

    yield {
        "type": "done",
        "sources": sources,
        "retrieved": retrieved,
        "confidence": confidence,
        "grounded": True,
        "route": used_route,
    }

import asyncio
from fastapi.concurrency import run_in_threadpool

async def warmup_embedding_cache():
    """Pre-embeds the top 50 most frequent user queries."""
    await run_in_threadpool(_do_warmup)

def _do_warmup():
    from sqlalchemy import func
    from scholarai.storage import get_session
    from scholarai.storage.models import ChatMessage, get_cached_embedding, set_cached_embedding
    import scholarai.llm
    
    session = get_session()
    try:
        top_queries = (
            session.query(ChatMessage.content)
            .filter(ChatMessage.role == 'user')
            .group_by(ChatMessage.content)
            .order_by(func.count(ChatMessage.id).desc())
            .limit(50)
            .all()
        )
        
        if not top_queries:
            return
            
        emb = scholarai.llm.get_embeddings()
        for (query,) in top_queries:
            if not query.strip():
                continue
                
            cached = get_cached_embedding(session, query)
            if cached is None:
                try:
                    vector = emb.embed_query(query)
                    set_cached_embedding(session, query, vector, max_size=5000)
                except Exception as e:
                    print(f"Failed to embed warmup query '{query}': {e}")
    except Exception as e:
        print(f"Embedding warmup failed: {e}")
    finally:
        session.close()
