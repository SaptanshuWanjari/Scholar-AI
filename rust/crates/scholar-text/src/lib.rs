//! Pure CPU text-processing kernels for Scholar-AI.
//!
//! Kept independent of PyO3 so all kernels are unit-tested and benchmarked
//! directly via Cargo.

pub mod academic;

use scholar_core::{Result, ScholarError};

/// Configuration for [`chunk_text`] and [`chunk_texts_batch`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ChunkConfig {
    /// Maximum character budget per chunk (must be > 0).
    pub chunk_size: usize,
    /// Character overlap for sliding-window fallback when a paragraph exceeds `chunk_size`.
    pub chunk_overlap: usize,
}

impl Default for ChunkConfig {
    fn default() -> Self {
        Self {
            chunk_size: 800,
            chunk_overlap: 120,
        }
    }
}

/// Minimal scaffold health check used to verify the Rust crate linkage.
pub fn ping() -> &'static str {
    "scholar-text-ok"
}

/// Split `text` into chunks matching `scholarai.ingest.chunker._token_budget_chunks`.
///
/// Measures lengths in Unicode scalar values (matching Python's `len(str)`).
pub fn chunk_text(text: &str, config: ChunkConfig) -> Result<Vec<String>> {
    if config.chunk_size == 0 {
        return Err(ScholarError::InvalidConfig(
            "chunk_size must be greater than 0".to_string(),
        ));
    }

    let budget = config.chunk_size;
    let overlap = config.chunk_overlap;
    let mut chunks: Vec<String> = Vec::with_capacity((text.len() / budget).max(1));
    let mut current: Vec<&str> = Vec::new();
    let mut current_len: usize = 0;

    for raw_para in text.split("\n\n") {
        let para =
            raw_para.trim_matches(|c: char| c.is_whitespace() || ('\x1c'..='\x1f').contains(&c));
        if para.is_empty() {
            continue;
        }

        let plen = if para.is_ascii() {
            para.len()
        } else {
            para.chars().count()
        };

        if current_len + plen <= budget {
            current.push(para);
            current_len += plen;
        } else {
            if !current.is_empty() {
                chunks.push(current.join("\n\n"));
                current.clear();
                current_len = 0;
            }
            if plen > budget {
                sliding_window_into(para, plen, budget, overlap, &mut chunks);
            } else {
                current.push(para);
                current_len = plen;
            }
        }
    }

    if !current.is_empty() {
        chunks.push(current.join("\n\n"));
    }

    Ok(chunks)
}

/// Batch-chunk multiple texts with a single [`ChunkConfig`].
pub fn chunk_texts_batch<S: AsRef<str>>(
    texts: &[S],
    config: ChunkConfig,
) -> Result<Vec<Vec<String>>> {
    if config.chunk_size == 0 {
        return Err(ScholarError::InvalidConfig(
            "chunk_size must be greater than 0".to_string(),
        ));
    }
    let mut out = Vec::with_capacity(texts.len());
    for t in texts {
        out.push(chunk_text(t.as_ref(), config)?);
    }
    tracing::debug!(
        batch_len = texts.len(),
        chunk_size = config.chunk_size,
        chunk_overlap = config.chunk_overlap,
        "chunk_texts_batch completed"
    );
    Ok(out)
}

fn sliding_window_into(
    para: &str,
    char_len: usize,
    size: usize,
    overlap: usize,
    out: &mut Vec<String>,
) {
    let step = size.saturating_sub(overlap).max(1);
    if para.is_ascii() {
        let mut i = 0;
        while i < char_len {
            let end = (i + size).min(char_len);
            out.push(para[i..end].to_string());
            i += step;
        }
        return;
    }

    // Collect byte offsets of each Unicode scalar once for O(1) slice bounds.
    let mut byte_offsets: Vec<usize> = Vec::with_capacity(char_len + 1);
    for (byte_idx, _) in para.char_indices() {
        byte_offsets.push(byte_idx);
    }
    byte_offsets.push(para.len());

    let mut i = 0;
    while i < char_len {
        let end_char = (i + size).min(char_len);
        let start_byte = byte_offsets[i];
        let end_byte = byte_offsets[end_char];
        out.push(para[start_byte..end_byte].to_string());
        i += step;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use proptest::prelude::*;

    #[test]
    fn ping_returns_expected_marker() {
        assert_eq!(ping(), "scholar-text-ok");
    }

    #[test]
    fn invalid_chunk_size_returns_error() {
        let err = chunk_text(
            "hello",
            ChunkConfig {
                chunk_size: 0,
                chunk_overlap: 0,
            },
        )
        .unwrap_err();
        assert!(matches!(err, ScholarError::InvalidConfig(_)));
    }

    #[test]
    fn empty_and_whitespace_inputs_produce_no_chunks() {
        let cfg = ChunkConfig::default();
        assert!(chunk_text("", cfg).expect("valid cfg").is_empty());
        assert!(chunk_text("   \n\n \t \n\n ", cfg)
            .expect("valid cfg")
            .is_empty());
    }

    #[test]
    fn merges_paragraphs_within_budget_without_counting_separator() {
        let cfg = ChunkConfig {
            chunk_size: 10,
            chunk_overlap: 2,
        };
        // "aaaaa" (5) + "bbbbb" (5) == 10 <= 10 -> merged into one chunk.
        let out = chunk_text("aaaaa\n\nbbbbb\n\ncc", cfg).expect("valid cfg");
        assert_eq!(out, vec!["aaaaa\n\nbbbbb", "cc"]);
    }

    #[test]
    fn sliding_window_handles_unicode_and_zero_overlap() {
        let cfg = ChunkConfig {
            chunk_size: 3,
            chunk_overlap: 0,
        };
        let out = chunk_text("📚🚀✨🔥💡", cfg).expect("valid cfg");
        assert_eq!(out, vec!["📚🚀✨", "🔥💡"]);
    }

    #[test]
    fn overlap_equal_or_exceeding_size_steps_by_one() {
        let cfg = ChunkConfig {
            chunk_size: 3,
            chunk_overlap: 5,
        };
        let out = chunk_text("abcd", cfg).expect("valid cfg");
        assert_eq!(out, vec!["abc", "bcd", "cd", "d"]);
    }

    #[test]
    fn chunk_texts_batch_handles_empty_multi_and_invalid_cfg() {
        let cfg = ChunkConfig {
            chunk_size: 10,
            chunk_overlap: 2,
        };
        let empty: [&str; 0] = [];
        assert!(chunk_texts_batch(&empty, cfg)
            .expect("valid cfg")
            .is_empty());

        let batch = ["hello", "   ", "aaaaa\n\nbbbbb"];
        let out = chunk_texts_batch(&batch, cfg).expect("valid cfg");
        assert_eq!(out, vec![vec!["hello"], vec![], vec!["aaaaa\n\nbbbbb"]]);

        let err = chunk_texts_batch(
            &["hello"],
            ChunkConfig {
                chunk_size: 0,
                chunk_overlap: 0,
            },
        )
        .unwrap_err();
        assert!(matches!(err, ScholarError::InvalidConfig(_)));
    }

    proptest! {
        #[test]
        fn chunk_text_never_panics_and_preserves_non_empty_content(
            text in "\\PC{0,300}",
            chunk_size in 1usize..120,
            chunk_overlap in 0usize..120,
        ) {
            let cfg = ChunkConfig { chunk_size, chunk_overlap };
            let chunks = chunk_text(&text, cfg).expect("chunk_size >= 1");
            let has_non_ws_para = text.split("\n\n").any(|p| !p.trim().is_empty());
            prop_assert_eq!(!chunks.is_empty(), has_non_ws_para);
        }
    }
}
