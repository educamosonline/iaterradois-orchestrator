from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from src.database import get_session, Job, JobType as DBJobType, JobStatus as DBJobStatus, ServiceState
from src.schemas import DeployRequest, DeployResponse
from src.services.orchestrator import OrchestratorService
from src.config import settings
from src.logging_config import get_logger, audit_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/deploy", response_model=DeployResponse, status_code=status.HTTP_202_ACCEPTED)
async def deploy_service(
    request: DeployRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> DeployResponse:
    """Deploy a new version of a service"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found. Please provision first.",
        )

    old_version = service_state.version

    # Create job
    job = Job(
        type=DBJobType.DEPLOY,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service,
        version=request.version,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Log audit
    audit_logger.log_deploy(
        host=request.host,
        version=request.version,
        user=job.created_by,
        job_id=job.id,
    )

    # Execute deployment in background
    if not request.dry_run:
        orchestrator = OrchestratorService()
        background_tasks.add_task(
            orchestrator.deploy,
            job_id=job.id,
            request=request,
        )
    else:
        logger.info("Dry run mode - skipping actual deployment", job_id=job.id)

    return DeployResponse(
        job_id=job.id,
        status="accepted",
        message=f"Deployment job created for {request.host}",
        host=request.host,
        old_version=old_version,
        new_version=request.version,
        rollback_available=old_version is not None,
    )