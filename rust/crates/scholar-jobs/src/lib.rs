//! Pure-Rust durable job state machine, idempotency, retry backoff, and DLQ
//! transition planner for Scholar-AI.
//!
//! Intentionally has zero PyO3 or database-driver dependencies so all state
//! transitions remain deterministic and testable without Python or SQLite.

use scholar_core::{Result, ScholarError};

/// Maximum allowed length of a normalized idempotency key.
pub const MAX_IDEMPOTENCY_KEY_LEN: usize = 128;

/// Lifecycle states for a durable background job.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum JobStatus {
    Queued,
    Running,
    Done,
    Failed,
    DeadLetter,
}

impl JobStatus {
    /// Parse a persisted status string into [`JobStatus`].
    pub fn parse(raw: &str) -> Result<Self> {
        match raw {
            "queued" => Ok(Self::Queued),
            "running" => Ok(Self::Running),
            "done" => Ok(Self::Done),
            "failed" => Ok(Self::Failed),
            "dead_letter" => Ok(Self::DeadLetter),
            other => Err(ScholarError::InvalidInput(format!(
                "unknown job status: {other}"
            ))),
        }
    }

    /// Canonical lowercase string representation stored in SQLite and JSON.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Queued => "queued",
            Self::Running => "running",
            Self::Done => "done",
            Self::Failed => "failed",
            Self::DeadLetter => "dead_letter",
        }
    }

    /// Whether the job has reached a terminal state that will not auto-run.
    pub fn is_terminal(self) -> bool {
        matches!(self, Self::Done | Self::Failed | Self::DeadLetter)
    }
}

/// Decision returned by [`decide_idempotency`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IdempotencyDecision {
    CreateNew,
    ReturnExisting,
    Conflict,
}

impl IdempotencyDecision {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::CreateNew => "create_new",
            Self::ReturnExisting => "return_existing",
            Self::Conflict => "conflict",
        }
    }
}

/// Retry and exponential backoff configuration.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct RetryPolicy {
    pub max_attempts: u32,
    pub base_delay_ms: u64,
    pub max_delay_ms: u64,
}

impl RetryPolicy {
    pub fn validate(self) -> Result<()> {
        if self.max_attempts == 0 {
            return Err(ScholarError::InvalidConfig(
                "max_attempts must be >= 1".to_string(),
            ));
        }
        if self.max_delay_ms < self.base_delay_ms {
            return Err(ScholarError::InvalidConfig(
                "max_delay_ms must be >= base_delay_ms".to_string(),
            ));
        }
        Ok(())
    }
}

/// Outcome of evaluating a job failure against a [`RetryPolicy`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FailureDecision {
    pub next_status: JobStatus,
    pub next_attempts: u32,
    pub retry_delay_ms: Option<u64>,
    pub move_to_dlq: bool,
}

/// Action planned for an interrupted job during server startup recovery.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RecoveryActionKind {
    Requeue,
    MoveToDlq,
}

impl RecoveryActionKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Requeue => "requeue",
            Self::MoveToDlq => "move_to_dlq",
        }
    }
}

/// Planned recovery step for a single job row.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RecoveryAction {
    pub job_id: String,
    pub action: RecoveryActionKind,
    pub next_attempts: u32,
}

/// Normalize and validate an idempotency key.
pub fn normalize_idempotency_key(raw: &str) -> Result<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(ScholarError::InvalidInput(
            "idempotency key must not be empty".to_string(),
        ));
    }
    if trimmed.len() > MAX_IDEMPOTENCY_KEY_LEN {
        return Err(ScholarError::InvalidInput(format!(
            "idempotency key exceeds {MAX_IDEMPOTENCY_KEY_LEN} bytes"
        )));
    }
    if !trimmed.bytes().all(|b| b.is_ascii_graphic() || b == b' ') {
        return Err(ScholarError::InvalidInput(
            "idempotency key must contain printable ASCII characters".to_string(),
        ));
    }
    Ok(trimmed.to_string())
}

/// Decide whether a request with an idempotency key should create a new job,
/// return the existing job, or reject due to a kind mismatch.
pub fn decide_idempotency(
    existing_status: Option<&str>,
    existing_kind: Option<&str>,
    requested_kind: &str,
) -> Result<IdempotencyDecision> {
    if requested_kind.trim().is_empty() {
        return Err(ScholarError::InvalidInput(
            "requested_kind must not be empty".to_string(),
        ));
    }
    let Some(status_raw) = existing_status else {
        return Ok(IdempotencyDecision::CreateNew);
    };
    let _ = JobStatus::parse(status_raw)?;
    match existing_kind {
        Some(k) if k == requested_kind => Ok(IdempotencyDecision::ReturnExisting),
        _ => Ok(IdempotencyDecision::Conflict),
    }
}

/// Evaluate a job failure: either schedule an exponential-backoff retry or
/// move the job to the dead-letter queue once `max_attempts` is exhausted.
pub fn evaluate_failure(attempts: u32, policy: RetryPolicy) -> Result<FailureDecision> {
    policy.validate()?;
    let next_attempts = attempts.saturating_add(1);
    if next_attempts >= policy.max_attempts {
        return Ok(FailureDecision {
            next_status: JobStatus::DeadLetter,
            next_attempts,
            retry_delay_ms: None,
            move_to_dlq: true,
        });
    }
    let shift = next_attempts.saturating_sub(1).min(62);
    let factor = 1u64 << shift;
    let raw_delay = policy.base_delay_ms.saturating_mul(factor);
    let delay = raw_delay.min(policy.max_delay_ms);
    Ok(FailureDecision {
        next_status: JobStatus::Queued,
        next_attempts,
        retry_delay_ms: Some(delay),
        move_to_dlq: false,
    })
}

/// Plan startup recovery actions for non-terminal jobs found in the database.
///
/// `jobs` is a slice of `(job_id, status, attempts, max_attempts)`.
pub fn plan_startup_recovery(jobs: &[(String, String, u32, u32)]) -> Result<Vec<RecoveryAction>> {
    let mut actions = Vec::new();
    for (job_id, status_raw, attempts, max_attempts) in jobs {
        if *max_attempts == 0 {
            return Err(ScholarError::InvalidConfig(
                "max_attempts must be >= 1".to_string(),
            ));
        }
        let status = JobStatus::parse(status_raw)?;
        match status {
            JobStatus::Queued => {
                if *attempts >= *max_attempts {
                    actions.push(RecoveryAction {
                        job_id: job_id.clone(),
                        action: RecoveryActionKind::MoveToDlq,
                        next_attempts: *attempts,
                    });
                } else {
                    actions.push(RecoveryAction {
                        job_id: job_id.clone(),
                        action: RecoveryActionKind::Requeue,
                        next_attempts: *attempts,
                    });
                }
            }
            JobStatus::Running => {
                let next_attempts = attempts.saturating_add(1);
                if next_attempts >= *max_attempts {
                    actions.push(RecoveryAction {
                        job_id: job_id.clone(),
                        action: RecoveryActionKind::MoveToDlq,
                        next_attempts,
                    });
                } else {
                    actions.push(RecoveryAction {
                        job_id: job_id.clone(),
                        action: RecoveryActionKind::Requeue,
                        next_attempts,
                    });
                }
            }
            JobStatus::Done | JobStatus::Failed | JobStatus::DeadLetter => {}
        }
    }
    Ok(actions)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_key_trims_and_validates() {
        assert_eq!(normalize_idempotency_key("  abc-123  ").unwrap(), "abc-123");
        assert!(normalize_idempotency_key("   ").is_err());
        assert!(normalize_idempotency_key(&"x".repeat(129)).is_err());
        assert!(normalize_idempotency_key("bad\nkey").is_err());
    }

    #[test]
    fn idempotency_decision_cases() {
        assert_eq!(
            decide_idempotency(None, None, "ingest").unwrap(),
            IdempotencyDecision::CreateNew
        );
        assert_eq!(
            decide_idempotency(Some("running"), Some("ingest"), "ingest").unwrap(),
            IdempotencyDecision::ReturnExisting
        );
        assert_eq!(
            decide_idempotency(Some("dead_letter"), Some("ingest"), "ingest").unwrap(),
            IdempotencyDecision::ReturnExisting
        );
        assert_eq!(
            decide_idempotency(Some("done"), Some("reindex"), "ingest").unwrap(),
            IdempotencyDecision::Conflict
        );
        assert!(decide_idempotency(Some("bogus"), Some("ingest"), "ingest").is_err());
    }

    #[test]
    fn failure_backoff_and_dlq_transition() {
        let policy = RetryPolicy {
            max_attempts: 3,
            base_delay_ms: 1000,
            max_delay_ms: 5000,
        };
        let d1 = evaluate_failure(0, policy).unwrap();
        assert_eq!(d1.next_status, JobStatus::Queued);
        assert_eq!(d1.next_attempts, 1);
        assert_eq!(d1.retry_delay_ms, Some(1000));
        assert!(!d1.move_to_dlq);

        let d2 = evaluate_failure(1, policy).unwrap();
        assert_eq!(d2.next_status, JobStatus::Queued);
        assert_eq!(d2.next_attempts, 2);
        assert_eq!(d2.retry_delay_ms, Some(2000));
        assert!(!d2.move_to_dlq);

        let d3 = evaluate_failure(2, policy).unwrap();
        assert_eq!(d3.next_status, JobStatus::DeadLetter);
        assert_eq!(d3.next_attempts, 3);
        assert_eq!(d3.retry_delay_ms, None);
        assert!(d3.move_to_dlq);
    }

    #[test]
    fn failure_backoff_caps_and_avoids_overflow() {
        let policy = RetryPolicy {
            max_attempts: 100,
            base_delay_ms: 1000,
            max_delay_ms: 30_000,
        };
        let d = evaluate_failure(80, policy).unwrap();
        assert_eq!(d.retry_delay_ms, Some(30_000));
        assert!(!d.move_to_dlq);
    }

    #[test]
    fn startup_recovery_requeues_and_dlqs() {
        let jobs = vec![
            ("j1".into(), "queued".into(), 0, 3),
            ("j2".into(), "running".into(), 1, 3),
            ("j3".into(), "running".into(), 2, 3),
            ("j4".into(), "done".into(), 1, 3),
            ("j5".into(), "dead_letter".into(), 3, 3),
        ];
        let actions = plan_startup_recovery(&jobs).unwrap();
        assert_eq!(
            actions,
            vec![
                RecoveryAction {
                    job_id: "j1".into(),
                    action: RecoveryActionKind::Requeue,
                    next_attempts: 0,
                },
                RecoveryAction {
                    job_id: "j2".into(),
                    action: RecoveryActionKind::Requeue,
                    next_attempts: 2,
                },
                RecoveryAction {
                    job_id: "j3".into(),
                    action: RecoveryActionKind::MoveToDlq,
                    next_attempts: 3,
                },
            ]
        );
    }
}
