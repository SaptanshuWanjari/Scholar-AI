"""Durable, idempotent background-job service with retry backoff and DLQ.

State transitions, idempotency decisions, retry/DLQ evaluation, and startup
recovery planning delegate to ``scholar_rust`` when ``jobs.backend == "rust"``
(default), with a matching Python fallback when ``jobs.backend == "python"``.
"""

from __future__ import annotations

import logging
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy.exc import IntegrityError

from scholarai.api.worker_pool import get_pool
from scholarai.config import get_settings
from scholarai.storage import get_session
from scholarai.storage.models import BackgroundJob, DeadLetterJob

logger = logging.getLogger(__name__)

MAX_IDEMPOTENCY_KEY_LEN = 128
_VALID_STATUSES = {"queued", "running", "done", "failed", "dead_letter"}


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused for a different job kind."""


JobHandler = Callable[[str, dict], dict | None]
_HANDLERS: dict[str, JobHandler] = {}
_RETRY_TIMERS: set[threading.Timer] = set()
_TIMER_LOCK = threading.Lock()


def register_handler(kind: str, fn: JobHandler) -> None:
    """Register a durable job handler by ``kind``."""
    _HANDLERS[kind] = fn


def _jobs_backend() -> str:
    return get_settings().jobs.backend


def _rust_module():
    import scholar_rust  # noqa: PLC0415

    return scholar_rust


# ---------------------------------------------------------------------------
# Pure decision helpers (Rust default + Python fallback)
# ---------------------------------------------------------------------------


def normalize_idempotency_key(raw: str, backend: str | None = None) -> str:
    selected = backend or _jobs_backend()
    if selected == "rust":
        return _rust_module().normalize_idempotency_key(raw)
    trimmed = raw.strip()
    if not trimmed:
        raise ValueError("idempotency key must not be empty")
    if len(trimmed) > MAX_IDEMPOTENCY_KEY_LEN:
        raise ValueError(f"idempotency key exceeds {MAX_IDEMPOTENCY_KEY_LEN} bytes")
    if not all(32 <= ord(ch) <= 126 for ch in trimmed):
        raise ValueError("idempotency key must contain printable ASCII characters")
    return trimmed


def decide_idempotency(
    existing_status: str | None,
    existing_kind: str | None,
    requested_kind: str,
    backend: str | None = None,
) -> str:
    selected = backend or _jobs_backend()
    if selected == "rust":
        return _rust_module().decide_idempotency(
            existing_status, existing_kind, requested_kind
        )
    if not requested_kind.strip():
        raise ValueError("requested_kind must not be empty")
    if existing_status is None:
        return "create_new"
    if existing_status not in _VALID_STATUSES:
        raise ValueError(f"unknown job status: {existing_status}")
    if existing_kind == requested_kind:
        return "return_existing"
    return "conflict"


def evaluate_job_failure(
    attempts: int,
    max_attempts: int = 3,
    base_delay_ms: int = 1000,
    max_delay_ms: int = 30000,
    backend: str | None = None,
) -> tuple[str, int, int | None, bool]:
    selected = backend or _jobs_backend()
    if selected == "rust":
        return _rust_module().evaluate_job_failure(
            attempts, max_attempts, base_delay_ms, max_delay_ms
        )
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    if max_delay_ms < base_delay_ms:
        raise ValueError("max_delay_ms must be >= base_delay_ms")
    next_attempts = attempts + 1
    if next_attempts >= max_attempts:
        return ("dead_letter", next_attempts, None, True)
    shift = min(max(next_attempts - 1, 0), 62)
    delay = min(base_delay_ms * (1 << shift), max_delay_ms)
    return ("queued", next_attempts, delay, False)


def plan_startup_recovery(
    jobs: list[tuple[str, str, int, int]],
    backend: str | None = None,
) -> list[tuple[str, str, int]]:
    selected = backend or _jobs_backend()
    if selected == "rust":
        return _rust_module().plan_job_startup_recovery(jobs)
    actions: list[tuple[str, str, int]] = []
    for job_id, status, attempts, max_attempts in jobs:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if status not in _VALID_STATUSES:
            raise ValueError(f"unknown job status: {status}")
        if status == "queued":
            action = "move_to_dlq" if attempts >= max_attempts else "requeue"
            actions.append((job_id, action, attempts))
        elif status == "running":
            next_attempts = attempts + 1
            action = "move_to_dlq" if next_attempts >= max_attempts else "requeue"
            actions.append((job_id, action, next_attempts))
    return actions


# ---------------------------------------------------------------------------
# DB-backed CRUD + Idempotency + DLQ
# ---------------------------------------------------------------------------


def _job_out(job: BackgroundJob) -> dict:
    return {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "idempotencyKey": job.idempotency_key,
        "attempts": job.attempts,
        "maxAttempts": job.max_attempts,
        "label": job.label,
        "result": job.result,
        "error": job.error,
        "createdAt": job.created_at.isoformat() if job.created_at else "",
        "updatedAt": job.updated_at.isoformat() if job.updated_at else "",
    }


def _dlq_out(entry: DeadLetterJob) -> dict:
    return {
        "id": entry.id,
        "jobId": entry.job_id,
        "kind": entry.kind,
        "idempotencyKey": entry.idempotency_key,
        "label": entry.label,
        "payload": entry.payload,
        "error": entry.error,
        "attempts": entry.attempts,
        "replayedJobId": entry.replayed_job_id,
        "failedAt": entry.failed_at.isoformat() if entry.failed_at else "",
    }


def create_or_get_job(
    kind: str,
    label: str = "",
    payload: dict | None = None,
    idempotency_key: str | None = None,
    max_attempts: int | None = None,
) -> tuple[str, bool]:
    """Create a durable job, or return an existing job if ``idempotency_key`` matches."""
    cfg = get_settings().jobs
    resolved_max_attempts = max_attempts if max_attempts is not None else cfg.max_attempts
    norm_key = normalize_idempotency_key(idempotency_key) if idempotency_key else None

    session = get_session()
    try:
        if norm_key is not None:
            existing = (
                session.query(BackgroundJob)
                .filter(BackgroundJob.idempotency_key == norm_key)
                .first()
            )
            decision = decide_idempotency(
                existing.status if existing else None,
                existing.kind if existing else None,
                kind,
            )
            if decision == "return_existing" and existing is not None:
                return existing.id, False
            if decision == "conflict":
                raise IdempotencyConflictError(
                    f"Idempotency-Key '{norm_key}' already bound to kind '{existing.kind}'"
                )

        job_id = secrets.token_hex(8)
        row = BackgroundJob(
            id=job_id,
            kind=kind,
            status="queued",
            idempotency_key=norm_key,
            attempts=0,
            max_attempts=resolved_max_attempts,
            label=label,
            payload=payload,
        )
        session.add(row)
        try:
            session.commit()
            return job_id, True
        except IntegrityError:
            session.rollback()
            if norm_key is not None:
                existing = (
                    session.query(BackgroundJob)
                    .filter(BackgroundJob.idempotency_key == norm_key)
                    .first()
                )
                if existing is not None:
                    if existing.kind != kind:
                        raise IdempotencyConflictError(
                            f"Idempotency-Key '{norm_key}' already bound to kind '{existing.kind}'"
                        )
                    return existing.id, False
            raise
    finally:
        session.close()


def create_job(
    kind: str,
    label: str = "",
    payload: dict | None = None,
    idempotency_key: str | None = None,
) -> str:
    job_id, _ = create_or_get_job(
        kind=kind, label=label, payload=payload, idempotency_key=idempotency_key
    )
    return job_id


def find_active_job(kind: str, scope: str | None = None, course_id: int | None = None) -> dict | None:
    """Find an already queued/running job matching kind (+ optional scope/courseId)."""
    session = get_session()
    try:
        rows = (
            session.query(BackgroundJob)
            .filter(BackgroundJob.kind == kind, BackgroundJob.status.in_(["queued", "running"]))
            .order_by(BackgroundJob.created_at.desc())
            .all()
        )
        for job in rows:
            p = job.payload or {}
            if scope is not None and p.get("scope") != scope:
                continue
            if course_id is not None and p.get("courseId") != course_id:
                continue
            return _job_out(job)
        return None
    finally:
        session.close()


def _update(job_id: str, **fields) -> None:
    session = get_session()
    try:
        job = session.get(BackgroundJob, job_id)
        if job:
            for k, v in fields.items():
                setattr(job, k, v)
            session.commit()
    except Exception:  # noqa: BLE001 — status tracking must never break the task
        logger.exception("Failed updating job %s", job_id)
    finally:
        session.close()


def mark_running(job_id: str) -> None:
    _update(job_id, status="running", next_run_at=None)


def mark_done(job_id: str, result: dict | None = None) -> None:
    _update(job_id, status="done", result=result, error=None, next_run_at=None)


def mark_failed(job_id: str, error: str) -> None:
    _update(job_id, status="failed", error=error[:500])


def _move_to_dlq(session, job: BackgroundJob, error: str, attempts: int) -> str:
    dlq_id = secrets.token_hex(8)
    job.status = "dead_letter"
    job.attempts = attempts
    job.error = error[:500]
    job.next_run_at = None
    existing_dlq = (
        session.query(DeadLetterJob).filter(DeadLetterJob.job_id == job.id).first()
    )
    if existing_dlq is None:
        session.add(
            DeadLetterJob(
                id=dlq_id,
                job_id=job.id,
                kind=job.kind,
                idempotency_key=job.idempotency_key,
                label=job.label,
                payload=job.payload,
                error=error[:500],
                attempts=attempts,
            )
        )
    else:
        dlq_id = existing_dlq.id
        existing_dlq.error = error[:500]
        existing_dlq.attempts = attempts
    return dlq_id


def record_job_failure(job_id: str, error: str) -> tuple[str, int | None]:
    """Record a failure, scheduling retry or moving to DLQ if attempts exhausted."""
    cfg = get_settings().jobs
    session = get_session()
    try:
        job = session.get(BackgroundJob, job_id)
        if not job:
            return "failed", None
        next_status, next_attempts, delay_ms, move_to_dlq = evaluate_job_failure(
            attempts=job.attempts,
            max_attempts=job.max_attempts or cfg.max_attempts,
            base_delay_ms=cfg.base_delay_ms,
            max_delay_ms=cfg.max_delay_ms,
        )
        if move_to_dlq:
            _move_to_dlq(session, job, error, next_attempts)
        else:
            job.status = next_status
            job.attempts = next_attempts
            job.error = error[:500]
            job.next_run_at = (
                datetime.now(timezone.utc) + timedelta(milliseconds=delay_ms or 0)
            )
        session.commit()
        return next_status, delay_ms
    finally:
        session.close()


def _schedule_retry(job_id: str, delay_ms: int) -> None:
    delay_s = max(0.0, delay_ms / 1000.0)

    def _fire() -> None:
        with _TIMER_LOCK:
            _RETRY_TIMERS.discard(timer)
        try:
            enqueue_job(job_id)
        except Exception:  # noqa: BLE001
            logger.exception("Failed re-enqueuing retry for job %s", job_id)

    timer = threading.Timer(delay_s, _fire)
    timer.daemon = True
    with _TIMER_LOCK:
        _RETRY_TIMERS.add(timer)
    timer.start()


def cancel_pending_retries() -> None:
    """Cancel pending retry timers on shutdown (jobs remain queued in DB)."""
    with _TIMER_LOCK:
        timers = list(_RETRY_TIMERS)
        _RETRY_TIMERS.clear()
    for t in timers:
        t.cancel()


def _execute_job(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(BackgroundJob, job_id)
        if not job or job.status not in ("queued", "running"):
            return
        kind = job.kind
        payload = dict(job.payload or {})
    finally:
        session.close()

    handler = _HANDLERS.get(kind)
    if handler is None:
        record_job_failure(job_id, f"No handler registered for job kind '{kind}'")
        return

    mark_running(job_id)
    try:
        result = handler(job_id, payload)
        mark_done(job_id, result)
    except Exception as exc:  # noqa: BLE001
        next_status, delay_ms = record_job_failure(job_id, str(exc))
        if next_status == "queued" and delay_ms is not None:
            _schedule_retry(job_id, delay_ms)


def enqueue_job(job_id: str) -> None:
    """Submit a persisted job to the durable worker pool."""
    get_pool().submit(_execute_job, job_id)


def recover_interrupted_jobs() -> int:
    """Recover queued and interrupted running jobs from DB on server startup."""
    session = get_session()
    requeue_ids: list[str] = []
    try:
        rows = (
            session.query(BackgroundJob)
            .filter(BackgroundJob.status.in_(["queued", "running"]))
            .order_by(BackgroundJob.created_at.asc())
            .all()
        )
        if not rows:
            return 0
        plan_input = [
            (r.id, r.status, r.attempts, max(1, r.max_attempts or 3)) for r in rows
        ]
        actions = plan_startup_recovery(plan_input)
        by_id = {r.id: r for r in rows}
        for job_id, action, next_attempts in actions:
            job = by_id.get(job_id)
            if not job:
                continue
            if action == "move_to_dlq":
                _move_to_dlq(
                    session,
                    job,
                    job.error or "Job interrupted and max attempts exhausted",
                    next_attempts,
                )
            elif action == "requeue":
                job.status = "queued"
                job.attempts = next_attempts
                job.next_run_at = None
                requeue_ids.append(job.id)
        session.commit()
    finally:
        session.close()

    for job_id in requeue_ids:
        enqueue_job(job_id)
    return len(requeue_ids)


def list_jobs(limit: int = 50, offset: int = 0) -> list[dict]:
    session = get_session()
    try:
        rows = (
            session.query(BackgroundJob)
            .order_by(BackgroundJob.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [_job_out(j) for j in rows]
    finally:
        session.close()


def get_job(job_id: str) -> dict | None:
    session = get_session()
    try:
        job = session.get(BackgroundJob, job_id)
        return _job_out(job) if job else None
    finally:
        session.close()


def delete_job(job_id: str) -> None:
    session = get_session()
    try:
        job = session.get(BackgroundJob, job_id)
        if job:
            session.delete(job)
            session.commit()
    finally:
        session.close()


def list_dlq(limit: int = 50, offset: int = 0) -> list[dict]:
    session = get_session()
    try:
        rows = (
            session.query(DeadLetterJob)
            .order_by(DeadLetterJob.failed_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [_dlq_out(e) for e in rows]
    finally:
        session.close()


def replay_dlq_job(dlq_id: str) -> dict | None:
    """Create a fresh queued job from a DLQ entry and enqueue it."""
    cfg = get_settings().jobs
    session = get_session()
    new_job_id = secrets.token_hex(8)
    try:
        entry = session.get(DeadLetterJob, dlq_id)
        if not entry:
            return None
        new_job = BackgroundJob(
            id=new_job_id,
            kind=entry.kind,
            status="queued",
            idempotency_key=None,
            attempts=0,
            max_attempts=cfg.max_attempts,
            label=entry.label,
            payload=entry.payload,
        )
        session.add(new_job)
        entry.replayed_job_id = new_job_id
        session.commit()
        session.refresh(new_job)
        out = _job_out(new_job)
    finally:
        session.close()

    enqueue_job(new_job_id)
    return out


def delete_dlq_job(dlq_id: str) -> bool:
    session = get_session()
    try:
        entry = session.get(DeadLetterJob, dlq_id)
        if not entry:
            return False
        session.delete(entry)
        session.commit()
        return True
    finally:
        session.close()
