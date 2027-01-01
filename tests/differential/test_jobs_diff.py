"""Differential tests comparing Python fallback and Rust job state machine."""

from __future__ import annotations

import pytest

from scholarai.api import job_service


@pytest.mark.parametrize(
    "raw_key",
    [
        "abc-123",
        "  upload:course1:doc.pdf  ",
        "x" * 128,
    ],
)
def test_normalize_idempotency_key_matches(raw_key: str) -> None:
    py_val = job_service.normalize_idempotency_key(raw_key, backend="python")
    rs_val = job_service.normalize_idempotency_key(raw_key, backend="rust")
    assert py_val == rs_val


@pytest.mark.parametrize("bad_key", ["", "   ", "x" * 129, "bad\nkey", "bad\tkey"])
def test_normalize_idempotency_key_errors_match(bad_key: str) -> None:
    with pytest.raises(ValueError):
        job_service.normalize_idempotency_key(bad_key, backend="python")
    with pytest.raises(ValueError):
        job_service.normalize_idempotency_key(bad_key, backend="rust")


@pytest.mark.parametrize(
    "existing_status,existing_kind,requested_kind",
    [
        (None, None, "ingest"),
        ("queued", "ingest", "ingest"),
        ("running", "ingest", "ingest"),
        ("done", "ingest", "ingest"),
        ("dead_letter", "ingest", "ingest"),
        ("done", "reindex", "ingest"),
    ],
)
def test_decide_idempotency_matches(
    existing_status: str | None,
    existing_kind: str | None,
    requested_kind: str,
) -> None:
    py_dec = job_service.decide_idempotency(
        existing_status, existing_kind, requested_kind, backend="python"
    )
    rs_dec = job_service.decide_idempotency(
        existing_status, existing_kind, requested_kind, backend="rust"
    )
    assert py_dec == rs_dec


@pytest.mark.parametrize(
    "attempts,max_attempts,base_delay_ms,max_delay_ms",
    [
        (0, 3, 1000, 30000),
        (1, 3, 1000, 30000),
        (2, 3, 1000, 30000),
        (0, 1, 500, 5000),
        (5, 10, 1000, 5000),
    ],
)
def test_evaluate_job_failure_matches(
    attempts: int, max_attempts: int, base_delay_ms: int, max_delay_ms: int
) -> None:
    py_res = job_service.evaluate_job_failure(
        attempts, max_attempts, base_delay_ms, max_delay_ms, backend="python"
    )
    rs_res = job_service.evaluate_job_failure(
        attempts, max_attempts, base_delay_ms, max_delay_ms, backend="rust"
    )
    assert py_res == rs_res


def test_plan_startup_recovery_matches() -> None:
    sample = [
        ("j1", "queued", 0, 3),
        ("j2", "running", 1, 3),
        ("j3", "running", 2, 3),
        ("j4", "done", 1, 3),
        ("j5", "dead_letter", 3, 3),
    ]
    py_plan = job_service.plan_startup_recovery(sample, backend="python")
    rs_plan = job_service.plan_startup_recovery(sample, backend="rust")
    assert py_plan == rs_plan
