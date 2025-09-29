from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_session, Job, JobType as DBJobType, JobStatus as DBJobStatus
from src.schemas import ProvisionRequest, ProvisionResponse
from src.services.orchestrator import OrchestratorService
from src.config import settings
from src.logging_config import get_logger, audit_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/provision", response_model=ProvisionResponse, status_code=status.HTTP_202_ACCEPTED)
async def provision_service(
    request: ProvisionRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> ProvisionResponse:
    """Provision a new service with host, container, and TLS"""

    # Validate host is in service mapping
    service_config = settings.get_service_config(request.host)
    if not service_config:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Host {request.host} is not configured in service mapping",
        )

    # Check if service is already provisioned
    from sqlalchemy import select
    from src.database import ServiceState

    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    existing = result.scalar_one_or_none()

    if existing and not request.force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Service for {request.host} is already provisioned. Use force=true to override.",
        )

    # Create job
    job = Job(
        type=DBJobType.PROVISION,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=request.service.value,
        version=request.version,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Log audit
    audit_logger.log_provision(
        host=request.host,
        service=request.service.value,
        user=job.created_by,
        job_id=job.id,
    )

    # Execute provisioning in background
    if not request.dry_run:
        orchestrator = OrchestratorService()
        background_tasks.add_task(
            orchestrator.provision,
            job_id=job.id,
            request=request,
        )
    else:
        logger.info("Dry run mode - skipping actual provisioning", job_id=job.id)

    return ProvisionResponse(
        job_id=job.id,
        status="accepted",
        message=f"Provisioning job created for {request.host}",
        host=request.host,
        service=request.service.value,
        artifacts=None,
    )