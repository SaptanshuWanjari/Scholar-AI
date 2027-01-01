//! Embedded pure-Rust knowledge-graph query and ranking kernels.
//!
//! Ships inside the single-file Scholar-AI binary with zero external runtime
//! dependencies, providing multi-hop subgraph traversal, PageRank centrality,
//! and prerequisite path resolution.

use std::collections::{HashMap, HashSet, VecDeque};

use scholar_core::{Result, ScholarError};

/// Typed graph node passed to Rust graph kernels.
#[derive(Debug, Clone, PartialEq)]
pub struct GraphNodeInput {
    pub id: String,
    pub node_type: String,
    pub weight: f64,
}

/// Typed graph edge passed to Rust graph kernels.
#[derive(Debug, Clone, PartialEq)]
pub struct GraphEdgeInput {
    pub source: String,
    pub target: String,
    pub edge_type: String,
    pub confidence: f64,
}

/// Filtered subgraph result returning matching node IDs and edge indices.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubgraphResult {
    pub node_ids: Vec<String>,
    pub edge_indices: Vec<usize>,
}

/// Traverse an undirected/directed neighborhood up to `max_depth` from `center_id`,
/// filtering nodes by `allowed_types` (empty = allow all types).
pub fn query_subgraph(
    nodes: &[GraphNodeInput],
    edges: &[GraphEdgeInput],
    center_id: Option<&str>,
    max_depth: usize,
    allowed_types: &[String],
) -> Result<SubgraphResult> {
    let allow_all = allowed_types.is_empty();
    let allowed: HashSet<&str> = allowed_types.iter().map(String::as_str).collect();

    let node_type_by_id: HashMap<&str, &str> = nodes
        .iter()
        .map(|n| (n.id.as_str(), n.node_type.as_str()))
        .collect();

    let is_allowed = |id: &str| -> bool {
        if allow_all {
            return true;
        }
        node_type_by_id
            .get(id)
            .is_some_and(|t| allowed.contains(*t))
    };

    let selected_nodes: HashSet<&str> = match center_id {
        None => nodes
            .iter()
            .filter(|n| is_allowed(&n.id))
            .map(|n| n.id.as_str())
            .collect(),
        Some(cid) => {
            if !node_type_by_id.contains_key(cid) {
                return Err(ScholarError::InvalidInput(format!(
                    "center_id '{cid}' not found in graph"
                )));
            }
            let mut adj: HashMap<&str, Vec<&str>> = HashMap::new();
            for e in edges {
                adj.entry(e.source.as_str())
                    .or_default()
                    .push(e.target.as_str());
                adj.entry(e.target.as_str())
                    .or_default()
                    .push(e.source.as_str());
            }

            let mut visited: HashSet<&str> = HashSet::new();
            let mut queue: VecDeque<(&str, usize)> = VecDeque::new();
            visited.insert(cid);
            queue.push_back((cid, 0));

            while let Some((cur, depth)) = queue.pop_front() {
                if depth >= max_depth {
                    continue;
                }
                if let Some(neighbors) = adj.get(cur) {
                    for &nbr in neighbors {
                        if !visited.contains(nbr) && is_allowed(nbr) {
                            visited.insert(nbr);
                            queue.push_back((nbr, depth + 1));
                        }
                    }
                }
            }
            visited
        }
    };

    let mut node_ids: Vec<String> = nodes
        .iter()
        .filter(|n| selected_nodes.contains(n.id.as_str()))
        .map(|n| n.id.clone())
        .collect();
    node_ids.sort();

    let edge_indices: Vec<usize> = edges
        .iter()
        .enumerate()
        .filter(|(_, e)| {
            selected_nodes.contains(e.source.as_str()) && selected_nodes.contains(e.target.as_str())
        })
        .map(|(idx, _)| idx)
        .collect();

    Ok(SubgraphResult {
        node_ids,
        edge_indices,
    })
}

/// Compute PageRank centrality across `nodes` and `edges`.
pub fn compute_pagerank(
    nodes: &[GraphNodeInput],
    edges: &[GraphEdgeInput],
    damping: f64,
    iterations: usize,
) -> Result<Vec<(String, f64)>> {
    if !(0.0..=1.0).contains(&damping) || damping.is_nan() {
        return Err(ScholarError::InvalidConfig(
            "damping must be in [0.0, 1.0]".to_string(),
        ));
    }
    let n = nodes.len();
    if n == 0 {
        return Ok(Vec::new());
    }

    let idx_by_id: HashMap<&str, usize> = nodes
        .iter()
        .enumerate()
        .map(|(i, node)| (node.id.as_str(), i))
        .collect();

    let mut out_edges: Vec<Vec<usize>> = vec![Vec::new(); n];
    for e in edges {
        if let (Some(&u), Some(&v)) = (
            idx_by_id.get(e.source.as_str()),
            idx_by_id.get(e.target.as_str()),
        ) {
            out_edges[u].push(v);
        }
    }

    let n_f = n as f64;
    let mut rank = vec![1.0 / n_f; n];
    let mut next_rank = vec![0.0; n];

    for _ in 0..iterations {
        let base = (1.0 - damping) / n_f;
        next_rank.fill(base);

        let mut dangling_sum = 0.0;
        for (u, nbrs) in out_edges.iter().enumerate() {
            if nbrs.is_empty() {
                dangling_sum += rank[u];
            } else {
                let share = damping * rank[u] / (nbrs.len() as f64);
                for &v in nbrs {
                    next_rank[v] += share;
                }
            }
        }

        let dangling_share = damping * dangling_sum / n_f;
        for r in &mut next_rank {
            *r += dangling_share;
        }
        std::mem::swap(&mut rank, &mut next_rank);
    }

    let mut out: Vec<(String, f64)> = nodes
        .iter()
        .enumerate()
        .map(|(i, node)| (node.id.clone(), rank[i]))
        .collect();
    out.sort_by(|a, b| b.1.total_cmp(&a.1).then_with(|| a.0.cmp(&b.0)));
    Ok(out)
}

/// Find ordered prerequisite chain leading up to `target_id` over `prerequisite` edges.
pub fn shortest_prerequisite_path(
    nodes: &[GraphNodeInput],
    edges: &[GraphEdgeInput],
    target_id: &str,
) -> Result<Vec<String>> {
    if !nodes.iter().any(|n| n.id == target_id) {
        return Err(ScholarError::InvalidInput(format!(
            "target_id '{target_id}' not found"
        )));
    }

    let mut prereqs_of: HashMap<&str, Vec<&str>> = HashMap::new();
    for e in edges {
        if e.edge_type == "prerequisite" {
            prereqs_of
                .entry(e.target.as_str())
                .or_default()
                .push(e.source.as_str());
        }
    }

    let mut visited: HashSet<&str> = HashSet::new();
    let mut order: Vec<String> = Vec::new();
    let mut stack: Vec<(&str, bool)> = vec![(target_id, false)];

    while let Some((cur, expanded)) = stack.pop() {
        if expanded {
            order.push(cur.to_string());
            continue;
        }
        if !visited.insert(cur) {
            continue;
        }
        stack.push((cur, true));
        if let Some(parents) = prereqs_of.get(cur) {
            for &p in parents {
                if !visited.contains(p) {
                    stack.push((p, false));
                }
            }
        }
    }

    Ok(order)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_graph() -> (Vec<GraphNodeInput>, Vec<GraphEdgeInput>) {
        let nodes = vec![
            GraphNodeInput {
                id: "c1".into(),
                node_type: "concept".into(),
                weight: 1.0,
            },
            GraphNodeInput {
                id: "c2".into(),
                node_type: "concept".into(),
                weight: 1.0,
            },
            GraphNodeInput {
                id: "u1".into(),
                node_type: "unit".into(),
                weight: 1.0,
            },
            GraphNodeInput {
                id: "co1".into(),
                node_type: "co".into(),
                weight: 1.0,
            },
        ];
        let edges = vec![
            GraphEdgeInput {
                source: "c1".into(),
                target: "c2".into(),
                edge_type: "prerequisite".into(),
                confidence: 0.9,
            },
            GraphEdgeInput {
                source: "c2".into(),
                target: "u1".into(),
                edge_type: "belongs_to_unit".into(),
                confidence: 0.8,
            },
            GraphEdgeInput {
                source: "c2".into(),
                target: "co1".into(),
                edge_type: "maps_to_co".into(),
                confidence: 0.8,
            },
        ];
        (nodes, edges)
    }

    #[test]
    fn subgraph_filters_by_depth_and_type() {
        let (nodes, edges) = sample_graph();
        let res = query_subgraph(&nodes, &edges, Some("c1"), 1, &["concept".into()]).unwrap();
        assert_eq!(res.node_ids, vec!["c1", "c2"]);
        assert_eq!(res.edge_indices, vec![0]);
    }

    #[test]
    fn pagerank_sums_to_one() {
        let (nodes, edges) = sample_graph();
        let ranks = compute_pagerank(&nodes, &edges, 0.85, 20).unwrap();
        let total: f64 = ranks.iter().map(|(_, r)| r).sum();
        assert!((total - 1.0).abs() < 1e-6);
    }

    #[test]
    fn prerequisite_path_orders_prereq_first() {
        let (nodes, edges) = sample_graph();
        let path = shortest_prerequisite_path(&nodes, &edges, "c2").unwrap();
        assert_eq!(path, vec!["c1", "c2"]);
    }
}
