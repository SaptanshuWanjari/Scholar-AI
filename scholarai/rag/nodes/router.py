"""Query router node — classifies the user's query into a task label.

Uses LLM classification when no explicit route is set. Falls back to
quick_qa on errors. All study modes are wired.
"""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from scholarai.llm import get_llm
from scholarai.rag.prompts import ROUTER_SYSTEM
from scholarai.rag.state import GraphState

from scholarai.rag.nodes.generator import _ROUTE_PROMPTS

logger = logging.getLogger(__name__)
_WIRED = set(_ROUTE_PROMPTS.keys())
# Routes that produce creative/generative output without needing document retrieval.
_SKIP_RETRIEVAL_ROUTES = {"mermaid", "mindmap", "plantuml"}


def route_query(state: GraphState) -> GraphState:
    # If route is already set, skip LLM call.
    if state.get("route") and state["route"] in _WIRED:
        if state["route"] in _SKIP_RETRIEVAL_ROUTES:
            state["grounded"] = True
        return state

    query = state.get("query", "")

    # Classify via LLM.
    try:
        llm = get_llm("quick_qa")
        resp = llm.invoke(
            [SystemMessage(content=ROUTER_SYSTEM), HumanMessage(content=query)]
        )
        task = resp.content.strip().lower().replace(" ", "_")
    except Exception as exc:
        logger.warning("Router LLM classification failed: %s", exc)
        task = "quick_qa"

    # Validate task label.
    if task not in _WIRED:
        task = "quick_qa"

    state["route"] = task
    if task in _SKIP_RETRIEVAL_ROUTES:
        state["grounded"] = True
    return state
