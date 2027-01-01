//! Shared domain types and error definitions for Scholar-AI Rust crates.
//!
//! This crate intentionally has zero PyO3 dependencies so all core logic
//! remains testable without a Python runtime.

use thiserror::Error;

/// Errors returned by Scholar-AI core and text kernels.
#[derive(Debug, Error, PartialEq, Eq)]
pub enum ScholarError {
    /// Raised when configuration parameters violate domain invariants.
    #[error("invalid configuration: {0}")]
    InvalidConfig(String),
    /// Raised when caller-supplied data violates shape or value invariants.
    #[error("invalid input: {0}")]
    InvalidInput(String),
}

/// Result alias for Scholar-AI Rust crates.
pub type Result<T> = std::result::Result<T, ScholarError>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn error_formats_message() {
        let err = ScholarError::InvalidConfig("chunk_size must be > 0".to_string());
        assert_eq!(
            err.to_string(),
            "invalid configuration: chunk_size must be > 0"
        );
    }
}
