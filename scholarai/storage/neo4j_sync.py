"""Optional Neo4j Bolt synchronization and query helper.

Uses lazy ``neo4j`` import so single-file local-first deployments run without
requiring a Neo4j server or driver unless ``settings.neo4j.enabled`` is True.
"""

from __future__ import annotations

import logging
from typing import Any

from scholarai.config import get_settings

logger = logging.getLogger(__name__)


def _get_driver():
    cfg = get_settings().neo4j
    if not cfg.enabled or not cfg.uri:
        return None
    try:
        from neo4j import GraphDatabase  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Neo4j is enabled in config, but the 'neo4j' Python package is not installed."
        ) from exc
    return GraphDatabase.driver(cfg.uri, auth=(cfg.user, cfg.password))


def sync_graph_to_neo4j(
    *,
    course: str | None,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> dict[str, Any]:
    """Push normalized KG nodes and edges to Neo4j via idempotent MERGE Cypher."""
    driver = _get_driver()
    if driver is None:
        raise RuntimeError("Neo4j is disabled in configuration.")

    try:
        with driver.session() as neo_session:
            if course:
                neo_session.run("MERGE (c:Course {name: $name})", name=course)
            for n in nodes:
                ntype = n.get("nodeType", "concept")
                label = {
                    "concept": "Concept",
                    "unit": "SyllabusUnit",
                    "co": "CourseOutcome",
                    "paper": "QuestionPaper",
                }.get(ntype, "Concept")
                neo_session.run(
                    f"MERGE (n:{label} {{id: $id}}) "
                    "SET n.label = $label, n.description = $desc, n.course = $course, n.nodeType = $ntype",
                    id=str(n["id"]),
                    label=n.get("label", ""),
                    desc=n.get("description", ""),
                    course=course or "",
                    ntype=ntype,
                )
            for e in edges:
                rel = str(e.get("edgeType", "RELATED")).upper().replace("-", "_")
                neo_session.run(
                    f"MATCH (a {{id: $src}}), (b {{id: $tgt}}) "
                    f"MERGE (a)-[r:{rel} {{id: $eid}}]->(b) "
                    "SET r.label = $label, r.confidence = $conf, r.edgeType = $etype",
                    src=str(e["source"]),
                    tgt=str(e["target"]),
                    eid=str(e["id"]),
                    label=e.get("label", ""),
                    conf=float(e.get("confidence", 1.0)),
                    etype=e.get("edgeType", "semantic"),
                )
        return {"syncedNodes": len(nodes), "syncedEdges": len(edges), "status": "synced"}
    finally:
        driver.close()


def query_neo4j_graph(course: str | None = None) -> dict[str, Any] | None:
    """Fetch nodes and edges from Neo4j if enabled and reachable; return None on fallback."""
    cfg = get_settings().neo4j
    if not cfg.enabled:
        return None
    try:
        driver = _get_driver()
        if driver is None:
            return None
    except Exception as exc:
        logger.warning("Neo4j unavailable, falling back to Rust embedded graph: %s", exc)
        return None

    try:
        with driver.session() as neo_session:
            where = "WHERE n.course = $course" if course else ""
            node_recs = neo_session.run(
                f"MATCH (n) {where} RETURN n.id AS id, n.label AS label, "
                "n.description AS description, n.nodeType AS nodeType",
                course=course or "",
            )
            nodes = [
                {
                    "id": str(r["id"]),
                    "label": r["label"] or str(r["id"]),
                    "description": r["description"] or "",
                    "size": "medium",
                    "refCount": 1,
                    "sourceCount": 1,
                    "cluster": "neo4j",
                    "masteryStatus": "Unknown",
                    "masteryScore": 0.0,
                    "importance": 0.5,
                    "artifactCounts": {},
                    "depConceptId": None,
                    "nodeType": r["nodeType"] or "concept",
                }
                for r in node_recs
                if r["id"] is not None
            ]
            if not nodes:
                return None

            edge_recs = neo_session.run(
                "MATCH (a)-[r]->(b) "
                + ("WHERE a.course = $course AND b.course = $course " if course else "")
                + "RETURN r.id AS id, a.id AS src, b.id AS tgt, r.label AS label, "
                "r.edgeType AS edgeType, r.confidence AS confidence",
                course=course or "",
            )
            edges = [
                {
                    "id": str(r["id"] or f"{r['src']}-{r['tgt']}"),
                    "source": str(r["src"]),
                    "target": str(r["tgt"]),
                    "label": r["label"] or "related",
                    "edgeType": r["edgeType"] or "semantic",
                    "confidence": float(r["confidence"] or 1.0),
                }
                for r in edge_recs
            ]
            return {"nodes": nodes, "edges": edges, "source": "neo4j"}
    except Exception as exc:
        logger.warning("Neo4j query failed, falling back to Rust embedded graph: %s", exc)
        return None
    finally:
        driver.close()
