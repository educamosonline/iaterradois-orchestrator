from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, desc, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_session, Job, JobStatus as DBJobStatus
from src.schemas import JobResponse, JobListResponse, JobStatus, JobType
from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/jobs/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str,
    session: AsyncSession = Depends(get_session),
) -> JobResponse:
    """Get job by ID"""
    result = await session.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    return JobResponse.model_validate(job)


@router.get("/jobs", response_model=JobListResponse)
async def list_jobs(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    status: Optional[JobStatus] = None,
    type: Optional[JobType] = None,
    host: Optional[str] = None,
    service: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
) -> JobListResponse:
    """List jobs with optional filtering"""

    # Build query
    query = select(Job)

    # Apply filters
    filters = []
    if status:
        filters.append(Job.status == DBJobStatus[status.value.upper()])
    if type:
        filters.append(Job.type == type.value)
    if host:
        filters.append(Job.host == host)
    if service:
        filters.append(Job.service == service)

    if filters:
        query = query.where(and_(*filters))

    # Order by creation time (newest first)
    query = query.order_by(desc(Job.created_at))

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_query)
    total = total_result.scalar() or 0

    # Apply pagination
    offset = (page - 1) * per_page
    query = query.offset(offset).limit(per_page)

    # Execute query
    result = await session.execute(query)
    jobs = result.scalars().all()

    return JobListResponse(
        jobs=[JobResponse.model_validate(job) for job in jobs],
        total=total,
        page=page,
        per_page=per_page,
    )


@router.get("/jobs/{job_id}/logs")
async def get_job_logs(
    job_id: str,
    tail: int = Query(100, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
) -> Dict[str, Any]:
    """Get job logs"""
    result = await session.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    logs = job.logs or ""
    log_lines = logs.split("\n")

    # Apply tail if specified
    if tail and len(log_lines) > tail:
        log_lines = log_lines[-tail:]

    return {
        "job_id": job_id,
        "status": job.status.value,
        "lines": len(log_lines),
        "logs": "\n".join(log_lines),
    }


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
    job_id: str,
    session: AsyncSession = Depends(get_session),
) -> JobResponse:
    """Cancel a running job"""
    result = await session.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()

    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.status not in [DBJobStatus.PENDING, DBJobStatus.RUNNING]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    # Update job status
    job.status = DBJobStatus.CANCELLED
    job.completed_at = datetime.utcnow()
    job.error = "Job cancelled by user"

    await session.commit()

    logger.info("Job cancelled", job_id=job_id)

    return JobResponse.model_validate(job)


@router.delete("/jobs", status_code=status.HTTP_204_NO_CONTENT)
async def cleanup_jobs(
    older_than_days: int = Query(30, ge=1, le=365),
    dry_run: bool = Query(False),
    session: AsyncSession = Depends(get_session),
):
    """Clean up old completed jobs"""
    cutoff_date = datetime.utcnow() - timedelta(days=older_than_days)

    # Find jobs to delete
    query = select(Job).where(
        and_(
            Job.completed_at < cutoff_date,
            Job.status.in_([DBJobStatus.SUCCEEDED, DBJobStatus.FAILED, DBJobStatus.CANCELLED]),
        )
    )

    result = await session.execute(query)
    jobs_to_delete = result.scalars().all()

    logger.info(
        f"Found {len(jobs_to_delete)} jobs to clean up",
        older_than_days=older_than_days,
        dry_run=dry_run,
    )

    if not dry_run and jobs_to_delete:
        for job in jobs_to_delete:
            await session.delete(job)
        await session.commit()

    if dry_run:
        return {
            "message": f"Would delete {len(jobs_to_delete)} jobs",
            "job_ids": [j.id for j in jobs_to_delete],
        }