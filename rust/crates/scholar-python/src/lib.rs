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

/// Native Python extension module `scholar_rust`.
#[pymodule]
fn scholar_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_text, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_texts_batch, m)?)?;
    m.add_function(wrap_pyfunction!(detect_overlapping_doc, m)?)?;
    m.add_function(wrap_pyfunction!(detect_overlapping_doc_flat, m)?)?;
    m.add_function(wrap_pyfunction!(cluster_similar_vectors, m)?)?;
    Ok(())
}
