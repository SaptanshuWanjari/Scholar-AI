"""Rewriter node — generates a better search query if retrieval fails."""

from __future__ import annotations

import logging

from scholarai.llm import get_llm
from scholarai.rag.prompts import CRAG_REWRITER_SYSTEM
from scholarai.rag.state import GraphState

logger = logging.getLogger(__name__)


def rewrite(state: GraphState) -> GraphState:
    query = state.get("query", "")

    # We want a slightly higher temperature for creative rewriting
    messages = [
        {"role": "system", "content": CRAG_REWRITER_SYSTEM},
        {"role": "user", "content": f"Original query: {query}"},
    ]

    try:
        llm = get_llm("quick_qa", temperature=0.7)
        response = llm.invoke(messages)
        rewritten_query = response.content.strip() or query
    except Exception as exc:
        logger.warning("Rewriter LLM call failed: %s", exc)
        rewritten_query = query

    state["search_query"] = rewritten_query
    state["loop_count"] = state.get("loop_count", 0) + 1

    return state
