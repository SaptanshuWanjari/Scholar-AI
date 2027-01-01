"""Integration tests for idempotent jobs, retry/DLQ, and startup recovery."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from scholarai.api import job_service
from scholarai.storage import get_session
from scholarai.storage.models import BackgroundJob


def test_idempotent_upload_returns_same_job(client: TestClient, sample_pdf: Path):
    client.post("/api/courses", json={"name": "IdempCourse"})
    headers = {"Idempotency-Key": "upload-sample-idemp-1"}

    with sample_pdf.open("rb") as f:
        r1 = client.post(
            "/api/documents/upload",
            files={"file": ("sample.pdf", f, "application/pdf")},
            data={"course": "IdempCourse"},
            headers=headers,
        )
    assert r1.status_code == 201
    job1 = r1.json()["jobId"]

    with sample_pdf.open("rb") as f:
        r2 = client.post(
            "/api/documents/upload",
            files={"file": ("sample.pdf", f, "application/pdf")},
            data={"course": "IdempCourse"},
            headers=headers,
        )
    assert r2.status_code == 201
    assert r2.json()["jobId"] == job1
    assert r2.json()["id"] == r1.json()["id"]


def test_idempotency_conflict_returns_409(client: TestClient, sample_pdf: Path):
    client.post("/api/courses", json={"name": "ConflictCourse"})
    key = "shared-key-conflict"

    r1 = client.post(
        "/api/documents/reindex-all",
        headers={"Idempotency-Key": key},
    )
    assert r1.status_code == 202

    with sample_pdf.open("rb") as f:
        r2 = client.post(
            "/api/documents/upload",
            files={"file": ("sample.pdf", f, "application/pdf")},
            data={"course": "ConflictCourse"},
            headers={"Idempotency-Key": key},
        )
    assert r2.status_code == 409


def test_job_retries_then_moves_to_dlq_and_replays(client: TestClient, monkeypatch):
    from scholarai.config import get_settings

    monkeypatch.setattr(get_settings().jobs, "base_delay_ms", 10)
    monkeypatch.setattr(get_settings().jobs, "max_delay_ms", 50)

    should_fail = True
    attempts_seen = 0

    def flaky_handler(job_id: str, payload: dict) -> dict:
        nonlocal attempts_seen
        attempts_seen += 1
        if should_fail:
            raise RuntimeError(f"boom-{attempts_seen}")
        return {"ok": True}

    job_service.register_handler("test_flaky", flaky_handler)

    job_id, created = job_service.create_or_get_job(
        kind="test_flaky",
        label="Flaky test job",
        payload={"x": 1},
        idempotency_key="flaky-dlq-test-1",
        max_attempts=2,
    )
    assert created is True
    job_service.enqueue_job(job_id)

    for _ in range(40):
        st = client.get(f"/api/jobs/{job_id}").json()["status"]
        if st in ("done", "dead_letter", "failed"):
            break
        time.sleep(0.05)

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "dead_letter"
    assert job["attempts"] == 2
    assert attempts_seen == 2

    dlq_list = client.get("/api/jobs/dlq").json()
    assert len(dlq_list) >= 1
    dlq_entry = next(e for e in dlq_list if e["jobId"] == job_id)
    assert dlq_entry["error"] == "boom-2"

    # Fix underlying condition and replay from DLQ
    should_fail = False
    replay_resp = client.post(f"/api/jobs/dlq/{dlq_entry['id']}/replay")
    assert replay_resp.status_code == 202
    replayed_id = replay_resp.json()["id"]

    for _ in range(40):
        st = client.get(f"/api/jobs/{replayed_id}").json()["status"]
        if st in ("done", "dead_letter", "failed"):
            break
        time.sleep(0.05)

    replayed = client.get(f"/api/jobs/{replayed_id}").json()
    assert replayed["status"] == "done"
    assert replayed["result"] == {"ok": True}

    del_resp = client.delete(f"/api/jobs/dlq/{dlq_entry['id']}")
    assert del_resp.status_code == 204


def test_startup_recovery_requeues_running_job(client: TestClient):
    ran = []

    def recover_handler(job_id: str, payload: dict) -> dict:
        ran.append(job_id)
        return {"recovered": True}

    job_service.register_handler("test_recover", recover_handler)

    job_id, _ = job_service.create_or_get_job(
        kind="test_recover",
        label="Interrupted job",
        payload={},
        max_attempts=3,
    )
    session = get_session()
    try:
        row = session.get(BackgroundJob, job_id)
        assert row is not None
        row.status = "running"
        session.commit()
    finally:
        session.close()

    count = job_service.recover_interrupted_jobs()
    assert count >= 1

    for _ in range(20):
        st = client.get(f"/api/jobs/{job_id}").json()["status"]
        if st in ("done", "dead_letter", "failed"):
            break
        time.sleep(0.05)

    assert job_id in ran
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
