"""Background-job & dead-letter-queue endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from scholarai.api import job_service
from scholarai.api.schemas import DeadLetterJobOut, JobOut

router = APIRouter(prefix="/api", tags=["jobs"])


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(limit: int = 50, offset: int = 0) -> list[JobOut]:
    return [JobOut(**j) for j in job_service.list_jobs(limit=limit, offset=offset)]


@router.get("/jobs/dlq", response_model=list[DeadLetterJobOut])
def list_dlq(limit: int = 50, offset: int = 0) -> list[DeadLetterJobOut]:
    return [DeadLetterJobOut(**e) for e in job_service.list_dlq(limit=limit, offset=offset)]


@router.post("/jobs/dlq/{dlq_id}/replay", response_model=JobOut, status_code=202)
def replay_dlq(dlq_id: str) -> JobOut:
    job = job_service.replay_dlq_job(dlq_id)
    if not job:
        raise HTTPException(status_code=404, detail="Dead-letter job not found")
    return JobOut(**job)


@router.delete("/jobs/dlq/{dlq_id}", status_code=204)
def delete_dlq(dlq_id: str) -> None:
    if not job_service.delete_dlq_job(dlq_id):
        raise HTTPException(status_code=404, detail="Dead-letter job not found")


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str) -> JobOut:
    job = job_service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobOut(**job)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str) -> None:
    job = job_service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    job_service.delete_job(job_id)
