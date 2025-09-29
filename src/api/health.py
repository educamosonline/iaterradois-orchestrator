from datetime import datetime
from typing import Dict
from fastapi import APIRouter, Depends, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.database import get_session, Job, ServiceState, JobStatus
from src.schemas import HealthResponse
from src.config import settings
from src.logging_config import get_logger
from src.services.docker_service import DockerService
from src.services.nginx_service import NginxService

logger = get_logger(__name__)
router = APIRouter()


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
async def health_check(session: AsyncSession = Depends(get_session)) -> HealthResponse:
    """Check orchestrator health status"""

    checks = {}

    # Check database
    try:
        await session.execute(select(func.count(Job.id)))
        checks["database"] = True
    except Exception as e:
        logger.error("Database health check failed", error=str(e))
        checks["database"] = False

    # Check Docker
    try:
        docker_service = DockerService()
        await docker_service.ping()
        checks["docker"] = True
    except Exception as e:
        logger.error("Docker health check failed", error=str(e))
        checks["docker"] = False

    # Check Nginx
    try:
        nginx_service = NginxService()
        checks["nginx"] = await nginx_service.is_running()
    except Exception as e:
        logger.error("Nginx health check failed", error=str(e))
        checks["nginx"] = False

    # Get job statistics
    jobs_stats = {}
    try:
        # Count jobs by status
        result = await session.execute(
            select(Job.status, func.count(Job.id))
            .group_by(Job.status)
        )
        for status_enum, count in result:
            jobs_stats[status_enum.value] = count

        # Count active services
        result = await session.execute(
            select(func.count(ServiceState.id))
            .where(ServiceState.enabled == True)
        )
        active_services = result.scalar() or 0
        jobs_stats["active_services"] = active_services

    except Exception as e:
        logger.error("Failed to get job statistics", error=str(e))
        jobs_stats = {"error": "Failed to retrieve statistics"}

    # Determine overall status
    all_healthy = all(checks.values())
    overall_status = "healthy" if all_healthy else "degraded"

    return HealthResponse(
        status=overall_status,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.utcnow(),
        checks=checks,
        jobs=jobs_stats,
    )


@router.get("/readyz", status_code=status.HTTP_200_OK)
async def readiness_check(session: AsyncSession = Depends(get_session)) -> Dict[str, str]:
    """Kubernetes-style readiness check"""
    try:
        # Simple DB check
        await session.execute(select(func.count(Job.id)))
        return {"status": "ready"}
    except Exception:
        return {"status": "not ready"}


@router.get("/livez", status_code=status.HTTP_200_OK)
async def liveness_check() -> Dict[str, str]:
    """Kubernetes-style liveness check"""
    return {"status": "alive"}