//! Thin PyO3 bindings for Scholar-AI Rust crates.
//!
//! Translates Python inputs/outputs and delegates all computation to pure
//! Rust crates (`scholar-core`, `scholar-text`).

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use scholar_core::ScholarError;

/// Convert a [`ScholarError`] into a Python exception.
#[allow(dead_code)]
fn to_py_err(err: ScholarError) -> PyErr {
    match err {
        ScholarError::InvalidConfig(msg) => PyValueError::new_err(msg),
    }
}

/// Minimal scaffold smoke check delegating to `scholar_text::ping`.
#[pyfunction]
fn ping() -> &'static str {
    scholar_text::ping()
}

/// Native Python extension module `scholar_rust`.
#[pymodule]
fn scholar_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(ping, m)?)?;
    Ok(())
}
