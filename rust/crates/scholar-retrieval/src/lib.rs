//! Pure CPU retrieval and similarity kernels for Scholar-AI.
//!
//! Kept independent of PyO3 so all kernels are unit-tested and benchmarked
//! directly via Cargo.

use std::cmp::Reverse;
use std::collections::HashMap;

use rayon::prelude::*;
use scholar_core::{Result, ScholarError};

/// Minimum `queries * corpus` pair count before enabling parallel `rayon` scan.
const PARALLEL_PAIR_THRESHOLD: usize = 50_000;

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
    let q_slices: Vec<&[f32]> = queries.iter().map(Vec::as_slice).collect();
    let c_slices: Vec<&[f32]> = corpus_vecs.iter().map(Vec::as_slice).collect();
    detect_overlapping_doc_slices(
        &q_slices,
        &c_slices,
        corpus_doc_ids,
        threshold,
        exclude_doc_id,
    )
}

/// Flat-buffer variant of [`detect_overlapping_doc`] avoiding nested `Vec<Vec<f32>>`
/// allocations across FFI boundaries.
pub fn detect_overlapping_doc_flat(
    queries_flat: &[f32],
    corpus_flat: &[f32],
    dim: usize,
    corpus_doc_ids: &[i64],
    threshold: f64,
    exclude_doc_id: Option<i64>,
) -> Result<Option<i64>> {
    if !threshold.is_finite() || !(0.0..=1.0).contains(&threshold) {
        return Err(ScholarError::InvalidConfig(format!(
            "threshold must be in [0.0, 1.0], got {threshold}"
        )));
    }
    if queries_flat.is_empty() || corpus_flat.is_empty() {
        if corpus_flat.is_empty() && !corpus_doc_ids.is_empty() {
            return Err(ScholarError::InvalidInput(format!(
                "corpus_flat is empty while corpus_doc_ids has length {}",
                corpus_doc_ids.len()
            )));
        }
        return Ok(None);
    }
    if dim == 0 {
        return Err(ScholarError::InvalidConfig(
            "dim must be greater than 0 for non-empty vectors".to_string(),
        ));
    }
    if !queries_flat.len().is_multiple_of(dim) {
        return Err(ScholarError::InvalidInput(format!(
            "queries_flat length ({}) must be a multiple of dim ({dim})",
            queries_flat.len()
        )));
    }
    if !corpus_flat.len().is_multiple_of(dim) {
        return Err(ScholarError::InvalidInput(format!(
            "corpus_flat length ({}) must be a multiple of dim ({dim})",
            corpus_flat.len()
        )));
    }

    let q_slices: Vec<&[f32]> = queries_flat.chunks_exact(dim).collect();
    let c_slices: Vec<&[f32]> = corpus_flat.chunks_exact(dim).collect();
    detect_overlapping_doc_slices(
        &q_slices,
        &c_slices,
        corpus_doc_ids,
        threshold,
        exclude_doc_id,
    )
}

fn detect_overlapping_doc_slices(
    queries: &[&[f32]],
    corpus_vecs: &[&[f32]],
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
    let total_pairs = queries.len().saturating_mul(corpus_vecs.len());
    tracing::debug!(
        queries = queries.len(),
        corpus = corpus_vecs.len(),
        parallel = total_pairs >= PARALLEL_PAIR_THRESHOLD,
        "detect_overlapping_doc_slices starting"
    );

    let best_match_for_query = |q_slice: &[f32]| -> Option<i64> {
        let q_inv = inv_norm(q_slice);
        if q_inv == 0.0 {
            return None;
        }

        let mut best_sim = f64::NEG_INFINITY;
        let mut best_idx: Option<usize> = None;

        for (idx, &c_slice) in corpus_vecs.iter().enumerate() {
            let c_inv = corpus_inv_norms[idx];
            if c_inv == 0.0 || c_slice.len() != q_slice.len() {
                continue;
            }
            let dot: f64 = q_slice
                .iter()
                .zip(c_slice.iter())
                .map(|(&a, &b)| (a as f64) * (b as f64))
                .sum();
            let sim = dot * q_inv * c_inv;
            if sim > best_sim {
                best_sim = sim;
                best_idx = Some(idx);
            }
        }

        best_idx.and_then(|idx| {
            let doc_id = corpus_doc_ids[idx];
            if Some(doc_id) != exclude_doc_id {
                Some(doc_id)
            } else {
                None
            }
        })
    };

    // Map doc_id -> (match_count, first_seen_sequence) for deterministic tie-breaking.
    let mut counts: HashMap<i64, (usize, usize)> = HashMap::new();
    let mut seen_seq = 0usize;
    let mut record_match = |doc_id: i64| {
        let entry = counts.entry(doc_id).or_insert_with(|| {
            let seq = seen_seq;
            seen_seq += 1;
            (0, seq)
        });
        entry.0 += 1;
    };

    if total_pairs >= PARALLEL_PAIR_THRESHOLD {
        let matches: Vec<Option<i64>> = queries
            .par_iter()
            .map(|&q_slice| best_match_for_query(q_slice))
            .collect();
        for doc_id in matches.into_iter().flatten() {
            record_match(doc_id);
        }
    } else {
        for &q_slice in queries {
            if let Some(doc_id) = best_match_for_query(q_slice) {
                record_match(doc_id);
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

/// Group flat `dim`-dimensional vectors into connected components where pairwise
/// cosine similarity is at least `threshold`.
///
/// Zero-norm or non-finite vectors never link to other vectors and remain singletons.
/// Returned clusters and their member indices are ordered deterministically by
/// ascending vector index.
pub fn cluster_similar_vectors(
    vecs_flat: &[f32],
    dim: usize,
    threshold: f64,
) -> Result<Vec<Vec<usize>>> {
    if !threshold.is_finite() || !(0.0..=1.0).contains(&threshold) {
        return Err(ScholarError::InvalidConfig(format!(
            "threshold must be in [0.0, 1.0], got {threshold}"
        )));
    }
    if vecs_flat.is_empty() {
        return Ok(Vec::new());
    }
    if dim == 0 {
        return Err(ScholarError::InvalidConfig(
            "dim must be greater than 0 for non-empty vectors".to_string(),
        ));
    }
    if !vecs_flat.len().is_multiple_of(dim) {
        return Err(ScholarError::InvalidInput(format!(
            "vecs_flat length ({}) must be a multiple of dim ({dim})",
            vecs_flat.len()
        )));
    }

    let vecs: Vec<&[f32]> = vecs_flat.chunks_exact(dim).collect();
    let n = vecs.len();
    let inv_norms: Vec<f64> = vecs.iter().map(|v| inv_norm(v)).collect();
    let mut parent: Vec<usize> = (0..n).collect();

    fn find(parent: &mut [usize], mut x: usize) -> usize {
        while parent[x] != x {
            parent[x] = parent[parent[x]];
            x = parent[x];
        }
        x
    }

    for i in 0..n {
        let inv_i = inv_norms[i];
        if inv_i == 0.0 {
            continue;
        }
        let vi = vecs[i];
        for j in (i + 1)..n {
            let inv_j = inv_norms[j];
            if inv_j == 0.0 {
                continue;
            }
            let dot: f64 = vi
                .iter()
                .zip(vecs[j].iter())
                .map(|(&a, &b)| (a as f64) * (b as f64))
                .sum();
            let sim = dot * inv_i * inv_j;
            if sim >= threshold {
                let ri = find(&mut parent, i);
                let rj = find(&mut parent, j);
                if ri != rj {
                    let (lo, hi) = if ri < rj { (ri, rj) } else { (rj, ri) };
                    parent[hi] = lo;
                }
            }
        }
    }

    let mut groups: HashMap<usize, usize> = HashMap::new();
    let mut clusters: Vec<Vec<usize>> = Vec::new();
    for idx in 0..n {
        let root = find(&mut parent, idx);
        if let Some(&cluster_idx) = groups.get(&root) {
            clusters[cluster_idx].push(idx);
        } else {
            groups.insert(root, clusters.len());
            clusters.push(vec![idx]);
        }
    }

    Ok(clusters)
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

    #[test]
    fn flat_variant_matches_nested_and_validates_shape() {
        let q_flat = [1.0_f32, 0.0, 0.9, 0.1, 0.0, 1.0];
        let c_flat = [1.0_f32, 0.0, 0.8, 0.2, 0.0, 1.0];
        let doc_ids = [10, 30, 20];

        assert_eq!(
            detect_overlapping_doc_flat(&q_flat, &c_flat, 2, &doc_ids, 0.5, None).expect("valid"),
            Some(10)
        );
        assert_eq!(
            detect_overlapping_doc_flat(&q_flat, &c_flat, 2, &doc_ids, 0.5, Some(10))
                .expect("valid"),
            None
        );
        assert!(matches!(
            detect_overlapping_doc_flat(&[1.0, 0.0, 0.0], &c_flat, 2, &doc_ids, 0.5, None),
            Err(ScholarError::InvalidInput(_))
        ));
        assert!(matches!(
            detect_overlapping_doc_flat(&q_flat, &c_flat, 0, &doc_ids, 0.5, None),
            Err(ScholarError::InvalidConfig(_))
        ));
    }

    #[test]
    fn cluster_similar_vectors_groups_deterministically_and_skips_zero_norm() {
        assert!(cluster_similar_vectors(&[], 2, 0.85)
            .expect("valid")
            .is_empty());

        // 0 and 2 are similar (~1.0), 1 is orthogonal, 3 is zero-norm, 4 is similar to 1.
        let vecs = [
            1.0_f32, 0.0, // 0
            0.0, 1.0, // 1
            0.99, 0.1, // 2
            0.0, 0.0, // 3 (zero norm)
            0.05, 0.99, // 4
        ];
        let clusters = cluster_similar_vectors(&vecs, 2, 0.85).expect("valid");
        assert_eq!(clusters, vec![vec![0, 2], vec![1, 4], vec![3]]);

        assert!(matches!(
            cluster_similar_vectors(&[1.0, 0.0, 0.0], 2, 0.85),
            Err(ScholarError::InvalidInput(_))
        ));
    }

    #[test]
    fn parallel_path_matches_sequential_tie_breaking() {
        // 100 queries x 500 corpus = 50_000 pairs (>= PARALLEL_PAIR_THRESHOLD).
        let mut q_flat = Vec::with_capacity(100 * 2);
        for i in 0..100 {
            if i % 2 == 0 {
                q_flat.extend_from_slice(&[1.0_f32, 0.0]);
            } else {
                q_flat.extend_from_slice(&[0.0_f32, 1.0]);
            }
        }
        let mut c_flat = Vec::with_capacity(500 * 2);
        let mut doc_ids = Vec::with_capacity(500);
        for i in 0..500 {
            if i % 2 == 0 {
                c_flat.extend_from_slice(&[1.0_f32, 0.0]);
                doc_ids.push(10);
            } else {
                c_flat.extend_from_slice(&[0.0_f32, 1.0]);
                doc_ids.push(20);
            }
        }
        // Tie 50 vs 50: first-seen query (i=0) matches doc 10.
        assert_eq!(
            detect_overlapping_doc_flat(&q_flat, &c_flat, 2, &doc_ids, 0.5, None).expect("valid"),
            Some(10)
        );
    }
}
