//! Thin PyO3 bindings for Scholar-AI Rust crates.
//!
//! Translates Python inputs/outputs and delegates all computation to pure
//! Rust crates (`scholar-core`, `scholar-retrieval`, `scholar-text`).

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::pybacked::PyBackedStr;
use scholar_core::ScholarError;
use scholar_text::ChunkConfig;

/// Convert a [`ScholarError`] into a Python exception.
fn to_py_err(err: ScholarError) -> PyErr {
    match err {
        ScholarError::InvalidConfig(msg) => PyValueError::new_err(msg),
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

/// Native Python extension module `scholar_rust`.
#[pymodule]
fn scholar_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_text, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_texts_batch, m)?)?;
    m.add_function(wrap_pyfunction!(detect_overlapping_doc, m)?)?;
    Ok(())
}
