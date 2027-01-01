//! Pure CPU retrieval and similarity kernels for Scholar-AI.
//!
//! Kept independent of PyO3 so all kernels are unit-tested and benchmarked
//! directly via Cargo.

use std::cmp::Reverse;
use std::collections::HashMap;

use scholar_core::{Result, ScholarError};

/// Compute inverse L2 norm in `f64`, returning `0.0` for zero-norm or non-finite vectors.
fn inv_norm(v: &[f32]) -> f64 {
    let sum_sq: f64 = v.iter().map(|&x| (x as f64) * (x as f64)).sum();
    if sum_sq <= 0.0 || !sum_sq.is_finite() {
        0.0
    } else {
        let inv = 1.0 / sum_sq.sqrt();
        if inv.is_finite() {
            inv
        } else {
            0.0
        }
    }
}

/// Find the existing document ID with highest chunk-level cosine overlap.
///
/// For each query embedding, finds the nearest corpus vector by cosine similarity.
/// Zero-norm or non-finite vectors are skipped. Matches belonging to
/// `exclude_doc_id` are ignored after nearest-neighbor selection, preserving
/// the Python reference behavior. Ties in match counts are broken deterministically
/// by first-seen document order (matching `collections.Counter.most_common(1)`).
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

    let corpus_inv_norms: Vec<f64> = corpus_vecs.iter().map(|v| inv_norm(v)).collect();
    // Map doc_id -> (match_count, first_seen_sequence) for deterministic tie-breaking.
    let mut counts: HashMap<i64, (usize, usize)> = HashMap::new();
    let mut seen_seq = 0usize;

    for q in queries {
        let q_inv = inv_norm(q);
        if q_inv == 0.0 {
            continue;
        }

        let mut best_sim = f64::NEG_INFINITY;
        let mut best_idx: Option<usize> = None;

        for (idx, c) in corpus_vecs.iter().enumerate() {
            let c_inv = corpus_inv_norms[idx];
            if c_inv == 0.0 || c.len() != q.len() {
                continue;
            }
            let dot: f64 = q
                .iter()
                .zip(c.iter())
                .map(|(&a, &b)| (a as f64) * (b as f64))
                .sum();
            let sim = dot * q_inv * c_inv;
            if sim > best_sim {
                best_sim = sim;
                best_idx = Some(idx);
            }
        }

        if let Some(idx) = best_idx {
            let doc_id = corpus_doc_ids[idx];
            if Some(doc_id) != exclude_doc_id {
                let entry = counts.entry(doc_id).or_insert_with(|| {
                    let seq = seen_seq;
                    seen_seq += 1;
                    (0, seq)
                });
                entry.0 += 1;
            }
        }
    }

    let Some((&top_doc, &(top_count, _))) = counts
        .iter()
        .max_by_key(|&(_, &(count, first_seq))| (count, Reverse(first_seq)))
    else {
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

        for bad in [-0.01, 1.01, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            let err = detect_overlapping_doc(&[], &[], &[], bad, None).unwrap_err();
            assert!(matches!(err, ScholarError::InvalidConfig(_)));
        }
    }

    #[test]
    fn zero_norm_and_non_finite_vectors_are_ignored() {
        let q = vec![
            vec![0.0, 0.0],
            vec![f32::NAN, 1.0],
            vec![f32::INFINITY, 0.0],
        ];
        let corpus = vec![vec![1.0, 0.0]];
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &[7], 0.3, None).expect("valid"),
            None
        );

        let q_valid = vec![vec![1.0, 0.0]];
        let zero_corpus = vec![vec![0.0, 0.0], vec![f32::NAN, 0.0]];
        assert_eq!(
            detect_overlapping_doc(&q_valid, &zero_corpus, &[7, 8], 0.3, None).expect("valid"),
            None
        );
    }

    #[test]
    fn subnormal_and_large_vectors_do_not_overflow() {
        let q = vec![vec![1e-40_f32, 0.0], vec![1e20_f32, 1e20_f32]];
        let corpus = vec![vec![0.0, 1.0], vec![1.0, 1.0]];
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &[10, 20], 0.5, None).expect("valid"),
            Some(20)
        );
    }

    #[test]
    fn detects_matching_doc_and_respects_exclude_doc_id_without_fallback() {
        let q = vec![vec![1.0, 0.0], vec![0.9, 0.1], vec![0.0, 1.0]];
        let corpus = vec![vec![1.0, 0.0], vec![0.8, 0.2], vec![0.0, 1.0]];
        let doc_ids = vec![10, 30, 20];

        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &doc_ids, 0.5, None).expect("valid"),
            Some(10)
        );
        // Nearest neighbors for first two queries belong to doc 10, so excluding 10
        // drops those votes rather than falling back to doc 30.
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &doc_ids, 0.5, Some(10)).expect("valid"),
            None
        );
    }

    #[test]
    fn ties_break_by_first_seen_order_and_exact_threshold_matches() {
        let q = vec![vec![1.0, 0.0], vec![0.0, 1.0]];
        let corpus_a = vec![vec![1.0, 0.0], vec![0.0, 1.0]];
        assert_eq!(
            detect_overlapping_doc(&q, &corpus_a, &[10, 20], 0.5, None).expect("valid"),
            Some(10)
        );

        let q_rev = vec![vec![0.0, 1.0], vec![1.0, 0.0]];
        assert_eq!(
            detect_overlapping_doc(&q_rev, &corpus_a, &[10, 20], 0.5, None).expect("valid"),
            Some(20)
        );
    }

    #[test]
    fn dimension_mismatch_and_negative_cosine_behave_cleanly() {
        let q = vec![vec![-1.0, 0.0], vec![1.0, 0.0, 0.0]];
        let corpus = vec![vec![1.0, 0.0], vec![0.0, 1.0]];
        // First query has negative cosine (0.0 >= -1.0, so doc 20 wins); second query dim-mismatches.
        assert_eq!(
            detect_overlapping_doc(&q, &corpus, &[10, 20], 0.5, None).expect("valid"),
            Some(20)
        );
    }
}
