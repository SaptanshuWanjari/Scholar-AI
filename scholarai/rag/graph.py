"""LangGraph wiring — assembles the router → retrieve → verify → generate pipeline
with conditional edges so future study modes slot in cleanly.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from scholarai.rag.nodes.data_analyzer import analyze_data
from scholarai.rag.nodes.decomposer import decompose
from scholarai.rag.nodes.generator import generate
from scholarai.rag.nodes.reranker import rerank
from scholarai.rag.nodes.retriever import retrieve
from scholarai.rag.nodes.router import _SKIP_RETRIEVAL_ROUTES, route_query
from scholarai.rag.nodes.verifier import verify
from scholarai.rag.nodes.rewriter import rewrite
from scholarai.rag.state import GraphState


def _should_retrieve(state: GraphState) -> str:
    route = state.get("route", "")
    if route in _SKIP_RETRIEVAL_ROUTES:
        return "generate"
    return "retrieve"


def _should_generate(state: GraphState) -> str:
    """After verification: decide whether to rewrite query, analyze data, or generate."""
    target = "analyze_data" if state.get("route") == "data_qa" else "generate"
    if state.get("grounded"):
        return target
    if state.get("loop_count", 0) < 3:
        return "rewrite"
    return target


def _should_rewrite_only(state: GraphState) -> str:
    """After verification in pre-generation graph: rewrite or stop."""
    if state.get("grounded") or state.get("loop_count", 0) >= 3:
        return "done"
    return "rewrite"


def build_graph() -> StateGraph:
    """Build and return (not compile) the LangGraph state graph.

    The caller compiles it to get a runnable.
    """
    builder = StateGraph(GraphState)

    builder.add_node("router", route_query)
    builder.add_node("decompose", decompose)
    builder.add_node("retrieve", retrieve)
    builder.add_node("rerank", rerank)
    builder.add_node("verify", verify)
    builder.add_node("rewrite", rewrite)
    builder.add_node("analyze_data", analyze_data)
    builder.add_node("generate", generate)

    builder.set_entry_point("router")

    # Router → decompose → retrieve (or direct to generate).
    builder.add_conditional_edges(
        "router",
        _should_retrieve,
        {"retrieve": "decompose", "generate": "generate"},
    )

    builder.add_edge("decompose", "retrieve")
    builder.add_edge("retrieve", "rerank")
    builder.add_edge("rerank", "verify")

    # Verification CRAG loop
    builder.add_conditional_edges(
        "verify",
        _should_generate,
        {"generate": "generate", "analyze_data": "analyze_data", "rewrite": "rewrite"},
    )
    builder.add_edge("rewrite", "retrieve")

    builder.add_edge("analyze_data", END)
    builder.add_edge("generate", END)

    return builder


def build_retrieval_graph() -> StateGraph:
    """Build the pre-generation RAG graph (router → decompose → CRAG loop) for streaming."""
    builder = StateGraph(GraphState)

    builder.add_node("router", route_query)
    builder.add_node("decompose", decompose)
    builder.add_node("retrieve", retrieve)
    builder.add_node("rerank", rerank)
    builder.add_node("verify", verify)
    builder.add_node("rewrite", rewrite)

    builder.set_entry_point("router")

    builder.add_conditional_edges(
        "router",
        _should_retrieve,
        {"retrieve": "decompose", "generate": END},
    )

    builder.add_edge("decompose", "retrieve")
    builder.add_edge("retrieve", "rerank")
    builder.add_edge("rerank", "verify")

    builder.add_conditional_edges(
        "verify",
        _should_rewrite_only,
        {"done": END, "rewrite": "rewrite"},
    )
    builder.add_edge("rewrite", "retrieve")

    return builder


_compiled_app = None
_compiled_retrieval_app = None


def get_rag_app():
    """Return a compiled LangGraph runnable (cached per process)."""
    global _compiled_app
    if _compiled_app is None:
        _compiled_app = build_graph().compile()
    return _compiled_app


def get_retrieval_app():
    """Return a compiled pre-generation LangGraph runnable (cached per process)."""
    global _compiled_retrieval_app
    if _compiled_retrieval_app is None:
        _compiled_retrieval_app = build_retrieval_graph().compile()
    return _compiled_retrieval_app
