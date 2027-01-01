//! Thin PyO3 bindings for Scholar-AI Rust crates.
//!
//! Translates Python inputs/outputs and delegates all computation to pure
//! Rust crates (`scholar-core`, `scholar-text`).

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

/// Native Python extension module `scholar_rust`.
#[pymodule]
fn scholar_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_text, m)?)?;
    m.add_function(wrap_pyfunction!(chunk_texts_batch, m)?)?;
    Ok(())
}
