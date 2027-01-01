//! Thin PyO3 bindings for Scholar-AI Rust crates.
//!
//! Translates Python inputs/outputs and delegates all computation to pure
//! Rust crates (`scholar-core`, `scholar-retrieval`, `scholar-text`).

use pyo3::buffer::PyBuffer;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::pybacked::PyBackedStr;
use scholar_core::ScholarError;
use scholar_text::ChunkConfig;

/// Convert a [`ScholarError`] into a Python exception.
fn to_py_err(err: ScholarError) -> PyErr {
    match err {
        ScholarError::InvalidConfig(msg) | ScholarError::InvalidInput(msg) => {
            PyValueError::new_err(msg)
        }
    }
}

/// Minimal scaffold health check delegating to `scholar_text::ping`.
#[pyfunction]
fn ping() -> &'static str {
    scholar_text::ping()
}

/// Chunk a single string, releasing the GIL during Rust execution.
#[pyfunction]
fn chunk_text(
    py: Python<'_>,
    text: &str,
    chunk_size: usize,
    chunk_overlap: usize,
) -> PyResult<Vec<String>> {
    let cfg = ChunkConfig {
        chunk_size,
        chunk_overlap,
    };
    py.detach(|| scholar_text::chunk_text(text, cfg))
        .map_err(to_py_err)
}

/// Chunk a batch of strings in one boundary call without copying input strings,
/// releasing the GIL during Rust computation.
#[pyfunction]
fn chunk_texts_batch(
    py: Python<'_>,
    texts: Vec<PyBackedStr>,
    chunk_size: usize,
    chunk_overlap: usize,
) -> PyResult<Vec<Vec<String>>> {
    let cfg = ChunkConfig {
        chunk_size,
        chunk_overlap,
    };
    py.detach(|| scholar_text::chunk_texts_batch(&texts, cfg))
        .map_err(to_py_err)
}

/// Detect the most overlapping existing document ID across a batch of query
/// embeddings, releasing the GIL during cosine similarity computation.
#[pyfunction]
#[pyo3(signature = (queries, corpus_vecs, corpus_doc_ids, threshold=0.30, exclude_doc_id=None))]
fn detect_overlapping_doc(
    py: Python<'_>,
    queries: Vec<Vec<f32>>,
    corpus_vecs: Vec<Vec<f32>>,
    corpus_doc_ids: Vec<i64>,
    threshold: f64,
    exclude_doc_id: Option<i64>,
) -> PyResult<Option<i64>> {
    py.detach(|| {
        scholar_retrieval::detect_overlapping_doc(
            &queries,
            &corpus_vecs,
            &corpus_doc_ids,
            threshold,
            exclude_doc_id,
        )
    })
    .map_err(to_py_err)
}

/// Flat-buffer variant of `detect_overlapping_doc` accepting contiguous 1D
/// `float32` / `int64` buffer-protocol objects (e.g. NumPy arrays) to avoid
/// per-row Python list allocations.
#[pyfunction]
#[pyo3(signature = (queries_flat, corpus_flat, dim, corpus_doc_ids, threshold=0.30, exclude_doc_id=None))]
fn detect_overlapping_doc_flat(
    py: Python<'_>,
    queries_flat: PyBuffer<f32>,
    corpus_flat: PyBuffer<f32>,
    dim: usize,
    corpus_doc_ids: PyBuffer<i64>,
    threshold: f64,
    exclude_doc_id: Option<i64>,
) -> PyResult<Option<i64>> {
    let q_vec = queries_flat.to_vec(py)?;
    let c_vec = corpus_flat.to_vec(py)?;
    let ids_vec = corpus_doc_ids.to_vec(py)?;
    py.detach(|| {
        scholar_retrieval::detect_overlapping_doc_flat(
            &q_vec,
            &c_vec,
            dim,
            &ids_vec,
            threshold,
            exclude_doc_id,
        )
    })
    .map_err(to_py_err)
}

/// Group flat `dim`-dimensional `float32` vectors into connected components
/// where pairwise cosine similarity is at least `threshold`.
#[pyfunction]
#[pyo3(signature = (vecs_flat, dim, threshold=0.85))]
fn cluster_similar_vectors(
    py: Python<'_>,
    vecs_flat: PyBuffer<f32>,
    dim: usize,
    threshold: f64,
) -> PyResult<Vec<Vec<usize>>> {
    let vecs = vecs_flat.to_vec(py)?;
    py.detach(|| scholar_retrieval::cluster_similar_vectors(&vecs, dim, threshold))
        .map_err(to_py_err)
}

/// Match concepts against syllabus units or CO descriptions using Rust token/substring matching.
#[pyfunction]
#[pyo3(signature = (concepts, targets, min_overlap=0.5))]
fn match_concepts_to_targets(
    py: Python<'_>,
    concepts: Vec<PyBackedStr>,
    targets: Vec<PyBackedStr>,
    min_overlap: f64,
) -> PyResult<Vec<Vec<usize>>> {
    py.detach(|| {
        scholar_text::academic::match_concepts_to_targets(&concepts, &targets, min_overlap)
    })
    .map_err(to_py_err)
}

/// Parse syllabus text into `(unit_number, title, body)` tuples in Rust.
#[pyfunction]
fn parse_syllabus_units(py: Python<'_>, text: &str) -> PyResult<Vec<(u32, String, String)>> {
    let units = py.detach(|| scholar_text::academic::parse_syllabus_units(text));
    Ok(units
        .into_iter()
        .map(|u| (u.unit_number, u.title, u.body))
        .collect())
}

/// Extract Course Outcomes `(code, description)` tuples in Rust.
#[pyfunction]
fn extract_course_outcomes(py: Python<'_>, text: &str) -> PyResult<Vec<(String, String)>> {
    let cos = py.detach(|| scholar_text::academic::extract_course_outcomes(text));
    Ok(cos.into_iter().map(|c| (c.code, c.description)).collect())
}

type QuestionMarkersTuple = (Option<String>, Option<String>, Option<u32>, bool);

/// Extract deterministic `(declared_co, declared_bloom, marks, is_or_alternative)` from question text.
#[pyfunction]
fn extract_question_markers(py: Python<'_>, text: &str) -> PyResult<QuestionMarkersTuple> {
    let m = py.detach(|| scholar_text::academic::extract_question_markers(text));
    Ok((
        m.declared_co,
        m.declared_bloom,
        m.marks,
        m.is_or_alternative,
    ))
}

/// Cluster repeated or near-identical texts using Rust token Jaccard similarity.
#[pyfunction]
#[pyo3(signature = (texts, jaccard_threshold=0.70))]
fn cluster_repeated_texts(
    py: Python<'_>,
    texts: Vec<PyBackedStr>,
    jaccard_threshold: f64,
) -> PyResult<Vec<Vec<usize>>> {
    py.detach(|| scholar_text::academic::cluster_repeated_texts(&texts, jaccard_threshold))
        .map_err(to_py_err)
}

/// Normalize and validate an idempotency key.
#[pyfunction]
fn normalize_idempotency_key(raw: &str) -> PyResult<String> {
    scholar_jobs::normalize_idempotency_key(raw).map_err(to_py_err)
}

/// Decide whether an idempotent job request should create a new job, return an
/// existing job, or raise a kind conflict.
#[pyfunction]
#[pyo3(signature = (existing_status, existing_kind, requested_kind))]
fn decide_idempotency(
    existing_status: Option<&str>,
    existing_kind: Option<&str>,
    requested_kind: &str,
) -> PyResult<&'static str> {
    scholar_jobs::decide_idempotency(existing_status, existing_kind, requested_kind)
        .map(|d| d.as_str())
        .map_err(to_py_err)
}

/// Evaluate a job failure against retry policy: returns
/// `(next_status, next_attempts, retry_delay_ms, move_to_dlq)`.
#[pyfunction]
#[pyo3(signature = (attempts, max_attempts=3, base_delay_ms=1000, max_delay_ms=30000))]
fn evaluate_job_failure(
    attempts: u32,
    max_attempts: u32,
    base_delay_ms: u64,
    max_delay_ms: u64,
) -> PyResult<(&'static str, u32, Option<u64>, bool)> {
    let policy = scholar_jobs::RetryPolicy {
        max_attempts,
        base_delay_ms,
        max_delay_ms,
    };
    let decision = scholar_jobs::evaluate_failure(attempts, policy).map_err(to_py_err)?;
    Ok((
        decision.next_status.as_str(),
        decision.next_attempts,
        decision.retry_delay_ms,
        decision.move_to_dlq,
    ))
}

/// Plan startup recovery for interrupted jobs: takes `[(job_id, status, attempts, max_attempts)]`
/// and returns `[(job_id, action, next_attempts)]`.
#[pyfunction]
fn plan_job_startup_recovery(
    py: Python<'_>,
    jobs: Vec<(String, String, u32, u32)>,
) -> PyResult<Vec<(String, &'static str, u32)>> {
    let actions = py
        .detach(|| scholar_jobs::plan_startup_recovery(&jobs))
        .map_err(to_py_err)?;
    Ok(actions
        .into_iter()
        .map(|a| (a.job_id, a.action.as_str(), a.next_attempts))
        .collect())
}

type GraphNodeTuple = (String, String, f64);
type GraphEdgeTuple = (String, String, String, f64);

/// Query an N-hop subgraph in Rust, releasing the GIL.
#[pyfunction]
#[pyo3(signature = (nodes, edges, center_id=None, max_depth=2, allowed_types=vec![]))]
fn query_subgraph(
    py: Python<'_>,
    nodes: Vec<GraphNodeTuple>,
    edges: Vec<GraphEdgeTuple>,
    center_id: Option<String>,
    max_depth: usize,
    allowed_types: Vec<String>,
) -> PyResult<(Vec<String>, Vec<usize>)> {
    let g_nodes: Vec<scholar_graph::GraphNodeInput> = nodes
        .into_iter()
        .map(|(id, node_type, weight)| scholar_graph::GraphNodeInput {
            id,
            node_type,
            weight,
        })
        .collect();
    let g_edges: Vec<scholar_graph::GraphEdgeInput> = edges
        .into_iter()
        .map(
            |(source, target, edge_type, confidence)| scholar_graph::GraphEdgeInput {
                source,
                target,
                edge_type,
                confidence,
            },
        )
        .collect();
    let res = py
        .detach(|| {
            scholar_graph::query_subgraph(
                &g_nodes,
                &g_edges,
                center_id.as_deref(),
                max_depth,
                &allowed_types,
            )
        })
        .map_err(to_py_err)?;
    Ok((res.node_ids, res.edge_indices))
}

/// Compute PageRank centrality over a knowledge graph in Rust.
#[pyfunction]
#[pyo3(signature = (nodes, edges, damping=0.85, iterations=20))]
fn compute_pagerank(
    py: Python<'_>,
    nodes: Vec<GraphNodeTuple>,
    edges: Vec<GraphEdgeTuple>,
    damping: f64,
    iterations: usize,
) -> PyResult<Vec<(String, f64)>> {
    let g_nodes: Vec<scholar_graph::GraphNodeInput> = nodes
        .into_iter()
        .map(|(id, node_type, weight)| scholar_graph::GraphNodeInput {
            id,
            node_type,
            weight,
        })
        .collect();
    let g_edges: Vec<scholar_graph::GraphEdgeInput> = edges
        .into_iter()
        .map(
            |(source, target, edge_type, confidence)| scholar_graph::GraphEdgeInput {
                source,
                target,
                edge_type,
                confidence,
            },
        )
        .collect();
    py.detach(|| scholar_graph::compute_pagerank(&g_nodes, &g_edges, damping, iterations))
        .map_err(to_py_err)
}

/// Native Python extension module `scholar_rust`.
#[pymodule]
fn scholar_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_text, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_texts_batch, m)?)?;
    m.add_function(wrap_pyfunction!(detect_overlapping_doc, m)?)?;
    m.add_function(wrap_pyfunction!(detect_overlapping_doc_flat, m)?)?;
    m.add_function(wrap_pyfunction!(cluster_similar_vectors, m)?)?;
    m.add_function(wrap_pyfunction!(parse_syllabus_units, m)?)?;
    m.add_function(wrap_pyfunction!(extract_course_outcomes, m)?)?;
    m.add_function(wrap_pyfunction!(extract_question_markers, m)?)?;
    m.add_function(wrap_pyfunction!(cluster_repeated_texts, m)?)?;
    m.add_function(wrap_pyfunction!(match_concepts_to_targets, m)?)?;
    m.add_function(wrap_pyfunction!(normalize_idempotency_key, m)?)?;
    m.add_function(wrap_pyfunction!(decide_idempotency, m)?)?;
    m.add_function(wrap_pyfunction!(evaluate_job_failure, m)?)?;
    m.add_function(wrap_pyfunction!(plan_job_startup_recovery, m)?)?;
    m.add_function(wrap_pyfunction!(query_subgraph, m)?)?;
    m.add_function(wrap_pyfunction!(compute_pagerank, m)?)?;
    Ok(())
}
