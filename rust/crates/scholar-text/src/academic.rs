//! Academic document parsing, marker extraction, and repetition clustering kernels.
//!
//! Pure Rust implementation with zero PyO3 or regex crate dependencies so it
//! compiles fast and can be unit-tested and benchmarked directly via Cargo.

use std::collections::{HashMap, HashSet};

use scholar_core::{Result, ScholarError};

/// A parsed syllabus unit or module extracted from a syllabus document.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SyllabusUnitParsed {
    /// Normalized 1-based unit number (Roman numerals converted to integers).
    pub unit_number: u32,
    /// Extracted unit title (empty if header only had the unit number).
    pub title: String,
    /// Body text belonging to this unit.
    pub body: String,
}

/// A parsed Course Outcome (`CO1`, `CO2`, ...) extracted from a document.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CourseOutcomeParsed {
    /// Normalized canonical code, e.g. `"CO1"`.
    pub code: String,
    /// Outcome description text.
    pub description: String,
}

/// Deterministic markers extracted from an exam or PYQ question string.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct QuestionMarkers {
    /// First declared CO code if present (e.g. `"CO2"`).
    pub declared_co: Option<String>,
    /// First declared Bloom level if present (e.g. `"BL3"`).
    pub declared_bloom: Option<String>,
    /// Extracted marks if present.
    pub marks: Option<u32>,
    /// Whether the question text begins with or contains an OR-choice separator.
    pub is_or_alternative: bool,
}

fn roman_to_u32(s: &str) -> Option<u32> {
    let upper = s.trim().to_ascii_uppercase();
    if upper.is_empty() || !upper.chars().all(|c| matches!(c, 'I' | 'V' | 'X')) {
        return None;
    }
    let val = |c: char| -> u32 {
        match c {
            'I' => 1,
            'V' => 5,
            'X' => 10,
            _ => 0,
        }
    };
    let chars: Vec<char> = upper.chars().collect();
    let mut total: i32 = 0;
    for i in 0..chars.len() {
        let cur = val(chars[i]) as i32;
        let next = if i + 1 < chars.len() {
            val(chars[i + 1]) as i32
        } else {
            0
        };
        if cur < next {
            total -= cur;
        } else {
            total += cur;
        }
    }
    if (1..=39).contains(&total) {
        Some(total as u32)
    } else {
        None
    }
}

fn parse_unit_header(line: &str) -> Option<(u32, String)> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    let lower = trimmed.to_ascii_lowercase();
    let rest = if let Some(r) = lower.strip_prefix("unit") {
        &trimmed[trimmed.len() - r.len()..]
    } else if let Some(r) = lower.strip_prefix("module") {
        &trimmed[trimmed.len() - r.len()..]
    } else {
        let r = lower.strip_prefix("chapter")?;
        &trimmed[trimmed.len() - r.len()..]
    };

    // Must be followed by whitespace, '-', or ':' (not e.g. "units of").
    let first = rest.chars().next()?;
    if !first.is_whitespace() && first != '-' && first != ':' {
        return None;
    }

    let after_sep = rest.trim_start_matches(|c: char| c.is_whitespace() || c == '-' || c == ':');
    let mut token_end = 0;
    for (idx, ch) in after_sep.char_indices() {
        if ch.is_ascii_alphanumeric() {
            token_end = idx + ch.len_utf8();
        } else {
            break;
        }
    }
    if token_end == 0 {
        return None;
    }

    let num_token = &after_sep[..token_end];
    let unit_number = num_token
        .parse::<u32>()
        .ok()
        .or_else(|| roman_to_u32(num_token))?;
    if unit_number == 0 {
        return None;
    }

    let remainder = &after_sep[token_end..];
    // Reject prose like "Unit 1 is about..." unless separated by :, ., -, –, — or EOL.
    let title = if remainder.trim().is_empty() {
        String::new()
    } else {
        let rem_trim = remainder.trim_start();
        let stripped = rem_trim.strip_prefix([':', '.', '-', '–', '—'])?;
        stripped.trim().to_string()
    };

    Some((unit_number, title))
}

/// Split syllabus text into structured units (`Unit I`, `Module 2`, `Chapter 3`, ...).
pub fn parse_syllabus_units(text: &str) -> Vec<SyllabusUnitParsed> {
    let mut units: Vec<SyllabusUnitParsed> = Vec::new();
    let mut current: Option<(u32, String, Vec<String>)> = None;

    for raw_line in text.lines() {
        if let Some((unit_num, title)) = parse_unit_header(raw_line) {
            if let Some((num, t, body_lines)) = current.take() {
                units.push(SyllabusUnitParsed {
                    unit_number: num,
                    title: if t.is_empty() {
                        format!("Unit {num}")
                    } else {
                        t
                    },
                    body: body_lines.join("\n").trim().to_string(),
                });
            }
            current = Some((unit_num, title, Vec::new()));
        } else if let Some((_, _, ref mut body_lines)) = current {
            body_lines.push(raw_line.trim_end().to_string());
        }
    }

    if let Some((num, t, body_lines)) = current {
        units.push(SyllabusUnitParsed {
            unit_number: num,
            title: if t.is_empty() {
                format!("Unit {num}")
            } else {
                t
            },
            body: body_lines.join("\n").trim().to_string(),
        });
    }

    units
}

fn parse_co_line(line: &str) -> Option<(String, String)> {
    let trimmed = line.trim();
    if trimmed.len() < 4 {
        return None;
    }
    let upper = trimmed.to_ascii_uppercase();
    if !upper.starts_with("CO") {
        return None;
    }
    let rest = trimmed[2..]
        .trim_start_matches(|c: char| c.is_whitespace() || matches!(c, '-' | '_' | '.'));
    let mut digits_end = 0;
    for (idx, ch) in rest.char_indices() {
        if ch.is_ascii_digit() {
            digits_end = idx + ch.len_utf8();
        } else {
            break;
        }
    }
    if digits_end == 0 {
        return None;
    }
    let num: u32 = rest[..digits_end].parse().ok()?;
    if num == 0 {
        return None;
    }
    let after_num = &rest[digits_end..];
    // Require a separator or whitespace after CO<n> so e.g. "CO2gas" doesn't match.
    let first_after = after_num.chars().next()?;
    if !first_after.is_whitespace() && !matches!(first_after, ':' | '.' | '-' | '–' | '—' | ')')
    {
        return None;
    }
    let desc = after_num
        .trim_start_matches(|c: char| {
            c.is_whitespace() || matches!(c, ':' | '.' | '-' | '–' | '—' | ')')
        })
        .trim();
    if desc.is_empty() {
        return None;
    }
    Some((format!("CO{num}"), desc.to_string()))
}

fn is_co_section_start(line: &str) -> bool {
    let lower = line
        .trim()
        .trim_end_matches([':', '-', '–', '—', ' '])
        .to_ascii_lowercase();
    matches!(
        lower.as_str(),
        "course outcomes" | "course outcome" | "outcomes"
    )
}

fn is_co_section_end(line: &str) -> bool {
    let lower = line.trim().to_ascii_lowercase();
    lower.starts_with("text book")
        || lower.starts_with("textbook")
        || lower.starts_with("reference book")
        || lower.starts_with("syllabus")
        || lower.starts_with("course objective")
        || parse_unit_header(line).is_some()
}

fn parse_numbered_item(line: &str) -> Option<(u32, String)> {
    let trimmed = line.trim();
    let mut digits_end = 0;
    for (idx, ch) in trimmed.char_indices() {
        if ch.is_ascii_digit() {
            digits_end = idx + ch.len_utf8();
        } else {
            break;
        }
    }
    if digits_end == 0 {
        return None;
    }
    let num: u32 = trimmed[..digits_end].parse().ok()?;
    let after = &trimmed[digits_end..];
    let stripped = after
        .strip_prefix('.')
        .or_else(|| after.strip_prefix(')'))?;
    let desc = stripped.trim();
    if desc.is_empty() {
        return None;
    }
    Some((num, desc.to_string()))
}

/// Extract Course Outcomes (`CO1`, `CO2`, ...) from syllabus or CO document text.
pub fn extract_course_outcomes(text: &str) -> Vec<CourseOutcomeParsed> {
    let mut seen: HashSet<String> = HashSet::new();
    let mut out: Vec<CourseOutcomeParsed> = Vec::new();
    let mut in_co_section = false;

    for line in text.lines() {
        if let Some((code, desc)) = parse_co_line(line) {
            if seen.insert(code.clone()) {
                out.push(CourseOutcomeParsed {
                    code,
                    description: desc,
                });
            }
            continue;
        }

        if is_co_section_start(line) {
            in_co_section = true;
            continue;
        }

        if in_co_section {
            if is_co_section_end(line) {
                in_co_section = false;
                continue;
            }
            if let Some((num, desc)) = parse_numbered_item(line) {
                let code = format!("CO{num}");
                if seen.insert(code.clone()) {
                    out.push(CourseOutcomeParsed {
                        code,
                        description: desc,
                    });
                }
            }
        }
    }

    out
}

/// Extract deterministic CO, Bloom (`BL1`..`BL6`), marks, and OR-choice markers from question text.
pub fn extract_question_markers(text: &str) -> QuestionMarkers {
    let mut markers = QuestionMarkers::default();
    let trimmed = text.trim();
    let upper = trimmed.to_ascii_uppercase();

    if upper.starts_with("OR ")
        || upper == "OR"
        || upper.contains("\nOR\n")
        || upper.contains("(OR)")
    {
        markers.is_or_alternative = true;
    }

    // Scan tokens for CO<n> and BL<1..6>.
    for raw_tok in upper
        .split(|c: char| c.is_whitespace() || matches!(c, '(' | ')' | '[' | ']' | ',' | ';' | ':'))
    {
        let tok = raw_tok.trim_matches(|c: char| matches!(c, '.' | '-' | '_'));
        if tok.is_empty() {
            continue;
        }
        if markers.declared_co.is_none() {
            if let Some(rest) = tok.strip_prefix("CO") {
                if !rest.is_empty() && rest.chars().all(|c| c.is_ascii_digit()) {
                    if let Ok(n) = rest.parse::<u32>() {
                        if n > 0 {
                            markers.declared_co = Some(format!("CO{n}"));
                        }
                    }
                }
            }
        }
        if markers.declared_bloom.is_none() {
            if let Some(rest) = tok.strip_prefix("BL").or_else(|| tok.strip_prefix('L')) {
                if rest.len() == 1 && ('1'..='6').contains(&rest.chars().next().unwrap_or('0')) {
                    markers.declared_bloom = Some(format!("BL{rest}"));
                }
            }
        }
    }

    // Scan for "<num> marks" or "<num>m".
    let tokens: Vec<&str> = upper.split_whitespace().collect();
    for i in 0..tokens.len() {
        let cur = tokens[i].trim_matches(|c: char| !c.is_ascii_alphanumeric());
        if let Some(num_str) = cur.strip_suffix("MARKS").or_else(|| cur.strip_suffix('M')) {
            if !num_str.is_empty() && num_str.chars().all(|c| c.is_ascii_digit()) {
                if let Ok(m) = num_str.parse::<u32>() {
                    if (1..=100).contains(&m) {
                        markers.marks = Some(m);
                        break;
                    }
                }
            }
        }
        if i + 1 < tokens.len() {
            let next = tokens[i + 1].trim_matches(|c: char| !c.is_ascii_alphabetic());
            if (next == "MARK" || next == "MARKS") && cur.chars().all(|c| c.is_ascii_digit()) {
                if let Ok(m) = cur.parse::<u32>() {
                    if (1..=100).contains(&m) {
                        markers.marks = Some(m);
                        break;
                    }
                }
            }
        }
    }

    markers
}

fn tokenize_norm(s: &str) -> HashSet<String> {
    s.split(|c: char| !c.is_ascii_alphanumeric())
        .filter(|w| w.len() >= 2)
        .map(|w| w.to_ascii_lowercase())
        .collect()
}

fn jaccard(a: &HashSet<String>, b: &HashSet<String>) -> f64 {
    if a.is_empty() && b.is_empty() {
        return 1.0;
    }
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }
    let inter = a.intersection(b).count() as f64;
    let union = a.union(b).count() as f64;
    inter / union
}

/// Group indices of `texts` into connected components where normalized text is identical
/// or token Jaccard similarity >= `jaccard_threshold`.
pub fn cluster_repeated_texts<S: AsRef<str>>(
    texts: &[S],
    jaccard_threshold: f64,
) -> Result<Vec<Vec<usize>>> {
    if !(0.0..=1.0).contains(&jaccard_threshold) || jaccard_threshold.is_nan() {
        return Err(ScholarError::InvalidConfig(
            "jaccard_threshold must be in [0.0, 1.0]".to_string(),
        ));
    }
    let n = texts.len();
    if n == 0 {
        return Ok(Vec::new());
    }

    let token_sets: Vec<HashSet<String>> =
        texts.iter().map(|t| tokenize_norm(t.as_ref())).collect();
    let mut adj: Vec<Vec<usize>> = vec![Vec::new(); n];

    // Exact normalized key bucketing first for O(n) exact matches.
    let mut exact_buckets: HashMap<String, Vec<usize>> = HashMap::new();
    for (idx, t) in texts.iter().enumerate() {
        let norm: String = t
            .as_ref()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || c.is_whitespace())
            .flat_map(|c| c.to_lowercase())
            .collect();
        exact_buckets.entry(norm).or_default().push(idx);
    }
    for bucket in exact_buckets.values() {
        if bucket.len() > 1 {
            for w in bucket.windows(2) {
                adj[w[0]].push(w[1]);
                adj[w[1]].push(w[0]);
            }
        }
    }

    for i in 0..n {
        for j in (i + 1)..n {
            if jaccard(&token_sets[i], &token_sets[j]) >= jaccard_threshold {
                adj[i].push(j);
                adj[j].push(i);
            }
        }
    }

    let mut visited = vec![false; n];
    let mut components: Vec<Vec<usize>> = Vec::new();
    for start in 0..n {
        if visited[start] {
            continue;
        }
        let mut stack = vec![start];
        visited[start] = true;
        let mut comp = Vec::new();
        while let Some(u) = stack.pop() {
            comp.push(u);
            for &v in &adj[u] {
                if !visited[v] {
                    visited[v] = true;
                    stack.push(v);
                }
            }
        }
        comp.sort_unstable();
        components.push(comp);
    }
    Ok(components)
}

/// Match each concept string to target strings (syllabus units or CO descriptions)
/// using substring match or token overlap >= `min_overlap`.
pub fn match_concepts_to_targets<S1: AsRef<str>, S2: AsRef<str>>(
    concepts: &[S1],
    targets: &[S2],
    min_overlap: f64,
) -> Result<Vec<Vec<usize>>> {
    if !(0.0..=1.0).contains(&min_overlap) || min_overlap.is_nan() {
        return Err(ScholarError::InvalidConfig(
            "min_overlap must be in [0.0, 1.0]".to_string(),
        ));
    }
    let target_lower: Vec<String> = targets
        .iter()
        .map(|t| t.as_ref().to_ascii_lowercase())
        .collect();
    let target_tokens: Vec<HashSet<String>> =
        targets.iter().map(|t| tokenize_norm(t.as_ref())).collect();

    let mut matches = Vec::with_capacity(concepts.len());
    for concept in concepts {
        let c_str = concept.as_ref();
        let c_lower = c_str.trim().to_ascii_lowercase();
        let c_tokens = tokenize_norm(c_str);
        let mut matched = Vec::new();
        for (idx, (t_low, t_tok)) in target_lower.iter().zip(target_tokens.iter()).enumerate() {
            if !c_lower.is_empty() && t_low.contains(&c_lower) {
                matched.push(idx);
                continue;
            }
            if !c_tokens.is_empty() {
                let overlap = c_tokens.intersection(t_tok).count() as f64 / c_tokens.len() as f64;
                if overlap >= min_overlap {
                    matched.push(idx);
                }
            }
        }
        matches.push(matched);
    }
    Ok(matches)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_roman_and_numeric_units() {
        let text = "\
Course Header
Unit I: Process Management
Processes, threads, scheduling.

Module 2 - Deadlocks
Resource allocation graphs, Banker's algorithm.

Unit IV: Memory Management
Paging and segmentation.
";
        let units = parse_syllabus_units(text);
        assert_eq!(units.len(), 3);
        assert_eq!(units[0].unit_number, 1);
        assert_eq!(units[0].title, "Process Management");
        assert!(units[0].body.contains("scheduling"));
        assert_eq!(units[1].unit_number, 2);
        assert_eq!(units[1].title, "Deadlocks");
        assert_eq!(units[2].unit_number, 4);
        assert_eq!(units[2].title, "Memory Management");
    }

    #[test]
    fn extracts_explicit_and_section_course_outcomes() {
        let text = "\
Course Outcomes:
1. Understand OS process scheduling algorithms.
2. Apply Banker's algorithm for deadlock avoidance.
CO3: Analyze virtual memory page replacement policies.
";
        let cos = extract_course_outcomes(text);
        assert_eq!(cos.len(), 3);
        assert_eq!(cos[0].code, "CO1");
        assert_eq!(cos[1].code, "CO2");
        assert_eq!(cos[2].code, "CO3");
        assert!(cos[2].description.contains("virtual memory"));
    }

    #[test]
    fn extracts_question_markers() {
        let q = "OR Explain Banker's algorithm with example. [10 marks] (CO2, BL3)";
        let m = extract_question_markers(q);
        assert_eq!(m.declared_co.as_deref(), Some("CO2"));
        assert_eq!(m.declared_bloom.as_deref(), Some("BL3"));
        assert_eq!(m.marks, Some(10));
        assert!(m.is_or_alternative);
    }

    #[test]
    fn clusters_repeated_questions() {
        let qs = [
            "Explain Banker's algorithm for deadlock avoidance.",
            "Explain Banker's algorithm for deadlock avoidance with example.",
            "What is virtual memory paging?",
        ];
        let clusters = cluster_repeated_texts(&qs, 0.70).expect("valid threshold");
        assert_eq!(clusters, vec![vec![0, 1], vec![2]]);
    }

    #[test]
    fn matches_concepts_to_units() {
        let concepts = ["Deadlock Avoidance", "Virtual Memory"];
        let targets = [
            "Unit 1: Process Scheduling and Threads",
            "Unit 2: Deadlocks, Prevention and Deadlock Avoidance",
            "Unit 3: Paging and Virtual Memory Management",
        ];
        let out = match_concepts_to_targets(&concepts, &targets, 0.5).expect("valid overlap");
        assert_eq!(out, vec![vec![1], vec![2]]);
    }
}
