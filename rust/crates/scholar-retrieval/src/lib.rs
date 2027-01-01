//! Pure CPU retrieval and similarity kernels for Scholar-AI.
//!
//! Kept independent of PyO3 so all kernels are unit-tested and benchmarked
//! directly via Cargo.

use std::collections::HashMap;

use scholar_core::{Result, ScholarError};

/// Compute inverse L2 norm, returning `0.0` for zero-norm or non-finite vectors.
fn inv_norm(v: &[f32]) -> f32 {
    let sum_sq: f64 = v.iter().map(|&x| (x as f64) * (x as f64)).sum();
    if sum_sq <= 0.0 || !sum_sq.is_finite() {
        0.0
    } else {
        (1.0 / sum_sq.sqrt()) as f32
    }
}

/// Find the existing document ID with highest chunk-level cosine overlap.
///
/// For each query embedding, finds the nearest corpus vector by cosine similarity.
/// Zero-norm query or corpus vectors are skipped. Matches belonging to
/// `exclude_doc_id` are ignored after nearest-neighbor selection, preserving
/// the Python reference behavior.
pub fn detect_overlapping_doc(
    queries: &[Vec<f32>],
    corpus_vecs: &[Vec<f32>],
    corpus_doc_ids: &[i64],
    threshold: f64,
    exclude_doc_id: Option<i64>,
) -> Result<Option<i64>> {
    if corpus_vecs.len() != corpus_doc_ids.len() {
        return Err(ScholarError::InvalidConfig(format!(
            "corpus_vecs length ({}) must match corpus_doc_ids length ({})",
            corpus_vecs.len(),
            corpus_doc_ids.len()
        )));
    }
    if !threshold.is_finite() || !(0.0..=1.0).contains(&threshold) {
        return Err(ScholarError::InvalidConfig(format!(
            "threshold must be in [0.0, 1.0], got {threshold}"
        )));
    }
    if queries.is_empty() || corpus_vecs.is_empty() {
        return Ok(None);
    }

    let corpus_inv_norms: Vec<f32> = corpus_vecs.iter().map(|v| inv_norm(v)).collect();
    let mut counts: HashMap<i64, usize> = HashMap::new();

    for q in queries {
        let q_inv = inv_norm(q);
        if q_inv == 0.0 {
            continue;
        }

        let mut best_sim = f32::NEG_INFINITY;
        let mut best_idx: Option<usize> = None;

        for (idx, c) in corpus_vecs.iter().enumerate() {
            let c_inv = corpus_inv_norms[idx];
            if c_inv == 0.0 || c.len() != q.len() {
                continue;
            }
            let dot: f32 = q.iter().zip(c.iter()).map(|(&a, &b)| a * b).sum();
            let sim = dot * q_inv * c_inv;
            if sim > best_sim {
                best_sim = sim;
                best_idx = Some(idx);
            }
        }

        if let Some(idx) = best_idx {
            let doc_id = corpus_doc_ids[idx];
            if Some(doc_id) != exclude_doc_id {
                *counts.entry(doc_id).or_insert(0) += 1;
            }
        }
    }

    let Some((&top_doc, &top_count)) = counts.iter().max_by_key(|&(_, count)| count) else {
        return Ok(None);
    };

    let overlap_pct = (top_count as f64) / (queries.len() as f64);
    if overlap_pct >= threshold {
        Ok(Some(top_doc))
    } else {
        Ok(None)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_inputs_return_none() {
        assert_eq!(
            detect_overlapping_doc(&[], &[], &[], 0.3, None).expect("valid"),
            None
        );
        assert_eq!(
            detect_overlapping_doc(&[vec![1.0, 0.0]], &[], &[], 0.3, None).expect("valid"),
            None
        );
    }

    #[test]
    fn invalid_inputs_return_error() {
        let err = detect_overlapping_doc(&[vec![1.0]], &[vec![1.0]], &[], 0.3, None).unwrap_err();
        assert!(matches!(err, ScholarError::InvalidConfig(_)));

        let err2 = detect_overlapping_doc(&[], &[], &[], 1.5, None).unwrap_err();
        assert!(matches!(err2, ScholarError::InvalidConfig(_)));
    }

    #[test]
    fn zero_norm_queries_are_ignored() {
        let q = vec![vec![0.0, 0.0], vec![0.0, 0.0]];
        let corpus = vec![vec![1.0, 0.0]];
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &[7], 0.3, None).expect("valid"),
            None
        );
    }

    #[test]
    fn detects_matching_doc_and_respects_exclude_doc_id() {
        let q = vec![vec![1.0, 0.0], vec![0.9, 0.1], vec![0.0, 1.0]];
        let corpus = vec![vec![1.0, 0.0], vec![0.0, 1.0]];
        let doc_ids = vec![10, 20];

        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &doc_ids, 0.5, None).expect("valid"),
            Some(10)
        );
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &doc_ids, 0.5, Some(10)).expect("valid"),
            None
        );
    }
}
