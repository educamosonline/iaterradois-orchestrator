from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from src.database import get_session, Job, JobType as DBJobType, JobStatus as DBJobStatus, ServiceState
from src.schemas import (
    EnableDisableRequest,
    RollbackRequest,
    RotateSecretsRequest,
    DeprovisionRequest,
    OperationResponse,
)
from src.services.orchestrator import OrchestratorService
from src.config import settings
from src.logging_config import get_logger, audit_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/enable", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def enable_service(
    request: EnableDisableRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> OperationResponse:
    """Enable a disabled service"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found",
        )

    if service_state.enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Service for {request.host} is already enabled",
        )

    # Create job
    job = Job(
        type=DBJobType.ENABLE,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Execute in background
    orchestrator = OrchestratorService()
    background_tasks.add_task(orchestrator.enable_service, job_id=job.id, request=request)

    return OperationResponse(
        job_id=job.id,
        status="accepted",
        message=f"Enable operation initiated for {request.host}",
        operation="enable",
        host=request.host,
    )


@router.post("/disable", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def disable_service(
    request: EnableDisableRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> OperationResponse:
    """Disable a service without removing it"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found",
        )

    if not service_state.enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Service for {request.host} is already disabled",
        )

    # Create job
    job = Job(
        type=DBJobType.DISABLE,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Execute in background
    orchestrator = OrchestratorService()
    background_tasks.add_task(orchestrator.disable_service, job_id=job.id, request=request)

    return OperationResponse(
        job_id=job.id,
        status="accepted",
        message=f"Disable operation initiated for {request.host}",
        operation="disable",
        host=request.host,
    )


@router.post("/rollback", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def rollback_service(
    request: RollbackRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> OperationResponse:
    """Rollback service to previous version"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found",
        )

    if not service_state.previous_version and not request.target_version:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No previous version available for rollback",
        )

    # Create job
    job = Job(
        type=DBJobType.ROLLBACK,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service,
        version=request.target_version or service_state.previous_version,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Execute in background
    orchestrator = OrchestratorService()
    background_tasks.add_task(orchestrator.rollback, job_id=job.id, request=request)

    return OperationResponse(
        job_id=job.id,
        status="accepted",
        message=f"Rollback operation initiated for {request.host}",
        operation="rollback",
        host=request.host,
        details={"target_version": job.version},
    )


@router.post("/rotate-secrets", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def rotate_secrets(
    request: RotateSecretsRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> OperationResponse:
    """Rotate secrets for a service"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found",
        )

    # Create job
    job = Job(
        type=DBJobType.ROTATE_SECRETS,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service,
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Execute in background
    orchestrator = OrchestratorService()
    background_tasks.add_task(orchestrator.rotate_secrets, job_id=job.id, request=request)

    return OperationResponse(
        job_id=job.id,
        status="accepted",
        message=f"Secret rotation initiated for {request.host}",
        operation="rotate_secrets",
        host=request.host,
        details={"secrets_to_rotate": request.secrets} if request.secrets else None,
    )


@router.post("/deprovision", response_model=OperationResponse, status_code=status.HTTP_202_ACCEPTED)
async def deprovision_service(
    request: DeprovisionRequest,
    background_tasks: BackgroundTasks,
    req: Request,
    session: AsyncSession = Depends(get_session),
) -> OperationResponse:
    """Deprovision a service completely"""

    # Check if service exists
    result = await session.execute(
        select(ServiceState).where(ServiceState.host == request.host)
    )
    service_state = result.scalar_one_or_none()

    if not service_state and not request.force:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service for {request.host} not found",
        )

    # Create job
    job = Job(
        type=DBJobType.DEPROVISION,
        status=DBJobStatus.PENDING,
        host=request.host,
        service=service_state.service if service_state else "unknown",
        params=request.model_dump(),
        created_by=getattr(req.state, "user", "unknown"),
    )

    session.add(job)
    await session.commit()
    await session.refresh(job)

    # Log audit
    audit_logger.log_deprovision(
        host=request.host,
        user=job.created_by,
        purge=request.purge,
        job_id=job.id,
    )

    # Execute in background
    orchestrator = OrchestratorService()
    background_tasks.add_task(orchestrator.deprovision, job_id=job.id, request=request)

    return OperationResponse(
        job_id=job.id,
        status="accepted",
        message=f"Deprovision operation initiated for {request.host}",
        operation="deprovision",
        host=request.host,
        details={"purge": request.purge, "backup": request.backup},
    )