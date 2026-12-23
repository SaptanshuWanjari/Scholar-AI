"""Decomposer node — decides if multi-hop helps, produces sub-queries."""

from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, SystemMessage

from scholarai.config import get_settings
from scholarai.llm import get_llm
from scholarai.rag.nodes.verifier import parse_json_object
from scholarai.rag.prompts import DECOMPOSER_SYSTEM
from scholarai.rag.state import GraphState

logger = logging.getLogger(__name__)


def decompose(state: GraphState) -> GraphState:
    s = get_settings()
    if not s.multi_hop.enabled:
        return state

    query = state.get("query", "")
    try:
        llm = get_llm("quick_qa")
        resp = llm.invoke([
            SystemMessage(content=DECOMPOSER_SYSTEM),
            HumanMessage(content=query),
        ])
        parsed = parse_json_object(resp.content)
        sub = parsed.get("sub_queries") if parsed else None
        if sub and len(sub) > 1:
            state["sub_queries"] = sub[:s.multi_hop.max_hops]
            logger.info("Decomposed query into: %s", sub)
    except Exception as exc:
        logger.warning("Decomposer failed: %s", exc)

    return state
