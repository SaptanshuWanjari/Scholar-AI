//! Pure CPU text-processing kernels for Scholar-AI.
//!
//! Kept independent of PyO3 so all kernels are unit-tested and benchmarked
//! directly via Cargo.

/// Minimal scaffold health check used to verify the Rust crate linkage.
pub fn ping() -> &'static str {
    "scholar-text-ok"
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ping_returns_expected_marker() {
        assert_eq!(ping(), "scholar-text-ok");
    }
}
