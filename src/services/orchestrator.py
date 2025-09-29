import asyncio
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from src.config import settings
from src.database import AsyncSessionLocal, Job, JobStatus as DBJobStatus, ServiceState
from src.schemas import (
    ProvisionRequest, DeployRequest, EnableDisableRequest,
    RollbackRequest, RotateSecretsRequest, DeprovisionRequest
)
from src.services.dns_service import DNSService
from src.services.nginx_service import NginxService
from src.services.tls_service import TLSService
from src.services.secrets_service import SecretsService
from src.services.docker_service import DockerService
from src.services.health_service import HealthService
from src.services.mongo_service import MongoService
from src.logging_config import get_logger, audit_logger

logger = get_logger(__name__)


class OrchestratorService:
    """Main orchestrator service that coordinates all operations"""

    def __init__(self):
        self.dns_service = DNSService()
        self.nginx_service = NginxService()
        self.tls_service = TLSService()
        self.secrets_service = SecretsService()
        self.docker_service = DockerService()
        self.health_service = HealthService()
        self.mongo_service = MongoService()

        # Import helpers to add methods to this class
        from src.services.orchestrator_helpers import OrchestratorHelpers
        self._helpers = OrchestratorHelpers(self)

        # Add helper methods to this class
        for method_name in dir(self._helpers):
            if method_name.startswith('_') and not method_name.startswith('__'):
                setattr(self, method_name, getattr(self._helpers, method_name))

    async def provision(self, job_id: str, request: ProvisionRequest) -> Dict[str, Any]:
        """
        Provision a new service with complete setup

        Args:
            job_id: Job identifier
            request: Provision request

        Returns:
            Provision results
        """
        logger.info(f"Starting provisioning job {job_id} for {request.host}")

        async with AsyncSessionLocal() as session:
            # Update job status
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Starting provisioning")

            try:
                # Get service configuration
                service_config = settings.get_service_config(request.host)
                if not service_config:
                    raise ValueError(f"No service configuration found for {request.host}")

                # Phase 1: DNS Validation
                logger.info(f"Phase 1: DNS validation for {request.host}")
                if not request.force:
                    dns_valid, dns_message = await self.dns_service.validate_host(request.host)
                    if not dns_valid:
                        raise ValueError(f"DNS validation failed: {dns_message}")

                await self._update_job_logs(session, job_id, f"DNS validation passed: {request.host}")

                # Phase 2: Generate secrets
                logger.info(f"Phase 2: Generating secrets for {request.service}")
                service_secrets = self.secrets_service.generate_service_secrets(
                    request.service.value, request.host
                )

                # Override with user-provided secrets
                for key, value in request.env_overrides.items():
                    if value == "auto":
                        continue  # Keep generated value
                    service_secrets[key] = value

                await self._update_job_logs(session, job_id, f"Generated {len(service_secrets)} secrets")

                # Phase 3: Create .env file
                logger.info(f"Phase 3: Creating environment configuration")
                env_path = await self._create_env_file(request.host, request.service.value, service_secrets)
                await self._update_job_logs(session, job_id, f"Created environment file: {env_path}")

                # Phase 4: Docker setup
                logger.info(f"Phase 4: Setting up Docker container")
                internal_port = request.ports.get("internal") if request.ports else service_config.get("port", 3000)

                container_id = await self._setup_docker_container(
                    request.host, request.service.value, request.version, internal_port, env_path
                )

                await self._update_job_logs(session, job_id, f"Created container: {container_id[:12]}")

                # Phase 5: Health check (internal)
                logger.info(f"Phase 5: Internal health check")
                if not await self.health_service.wait_for_service_health(
                    "127.0.0.1", internal_port, max_wait_time=60
                ):
                    raise RuntimeError("Internal health check failed")

                await self._update_job_logs(session, job_id, "Internal health check passed")

                # Phase 6: Nginx configuration
                logger.info(f"Phase 6: Creating Nginx configuration")
                nginx_config_path = await self.nginx_service.create_vhost(
                    host=request.host,
                    service=request.service.value,
                    port=internal_port,
                    tls_enabled=request.tls.mode != "disabled",
                    extra_headers=request.observability.extra_headers,
                    path_prefix=service_config.get("path"),
                )

                # Handle redirects (e.g., www -> apex)
                if service_config.get("type") == "redirect":
                    target = service_config.get("target")
                    await self.nginx_service.create_redirect(request.host, target)

                await self.nginx_service.enable_site(request.host)
                await self._update_job_logs(session, job_id, f"Created Nginx config: {nginx_config_path}")

                # Phase 7: TLS certificate
                if request.tls.mode != "disabled":
                    logger.info(f"Phase 7: Obtaining TLS certificate")
                    tls_result = await self.tls_service.obtain_certificate(
                        domain=request.host,
                        challenge_type=request.tls.challenge.value,
                        wildcard=request.tls.wildcard,
                    )

                    if not tls_result.get("success"):
                        logger.warning(f"TLS certificate failed: {tls_result.get('message')}")
                        # Continue without TLS for now
                    else:
                        await self._update_job_logs(session, job_id, "TLS certificate obtained")

                # Reload Nginx with new configuration
                await self.nginx_service.reload()

                # Phase 8: External health check
                logger.info(f"Phase 8: External health check")
                if not await self.health_service.wait_for_service_health(
                    request.host, 443 if request.tls.mode != "disabled" else 80,
                    path="/readyz", use_tls=request.tls.mode != "disabled", max_wait_time=60
                ):
                    logger.warning("External health check failed, but continuing")

                await self._update_job_logs(session, job_id, "External health check completed")

                # Phase 9: MongoDB setup (if needed)
                if request.db.needs_mongo:
                    logger.info(f"Phase 9: Setting up MongoDB")
                    mongo_result = await self._setup_mongodb(request.db.database, request.db.apply_indexes)
                    await self._update_job_logs(session, job_id, f"MongoDB setup: {mongo_result}")

                # Phase 10: Update service state
                await self._create_or_update_service_state(
                    session, request.host, request.service.value, request.version,
                    container_id, internal_port, service_secrets
                )

                # Mark job as completed
                artifacts = {
                    "container_id": container_id,
                    "nginx_config": nginx_config_path,
                    "env_file": env_path,
                    "internal_port": internal_port,
                    "tls_enabled": request.tls.mode != "disabled",
                }

                await self._update_job_status(
                    session, job_id, DBJobStatus.SUCCEEDED,
                    "Provisioning completed successfully",
                    artifacts=artifacts
                )

                logger.info(f"Provisioning completed successfully for {request.host}")
                return {"success": True, "artifacts": artifacts}

            except Exception as e:
                error_msg = f"Provisioning failed: {str(e)}"
                logger.error(error_msg, exc_info=e)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def deploy(self, job_id: str, request: DeployRequest) -> Dict[str, Any]:
        """Deploy new version of a service"""
        logger.info(f"Starting deployment job {job_id} for {request.host}")

        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Starting deployment")

            try:
                # Get current service state
                service_state = await self._get_service_state(session, request.host)
                if not service_state:
                    raise ValueError(f"Service not found: {request.host}")

                old_container_id = service_state.container_id
                old_version = service_state.version

                if request.zero_downtime:
                    # Blue-green deployment
                    result = await self._blue_green_deploy(session, job_id, request, service_state)
                else:
                    # Simple deployment with downtime
                    result = await self._simple_deploy(session, job_id, request, service_state)

                if result.get("success"):
                    # Update service state
                    service_state.version = request.version
                    service_state.previous_version = old_version
                    service_state.container_id = result.get("new_container_id")
                    service_state.previous_container_id = old_container_id
                    service_state.last_deployed_at = datetime.utcnow()

                    await session.commit()

                    await self._update_job_status(
                        session, job_id, DBJobStatus.SUCCEEDED,
                        "Deployment completed successfully",
                        artifacts=result.get("artifacts")
                    )

                return result

            except Exception as e:
                error_msg = f"Deployment failed: {str(e)}"
                logger.error(error_msg, exc_info=e)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def enable_service(self, job_id: str, request: EnableDisableRequest) -> Dict[str, Any]:
        """Enable a disabled service"""
        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Enabling service")

            try:
                # Enable Nginx site
                await self.nginx_service.enable_site(request.host)
                await self.nginx_service.reload()

                # Update service state
                service_state = await self._get_service_state(session, request.host)
                if service_state:
                    service_state.enabled = True
                    await session.commit()

                await self._update_job_status(
                    session, job_id, DBJobStatus.SUCCEEDED, "Service enabled successfully"
                )

                return {"success": True, "message": f"Service {request.host} enabled"}

            except Exception as e:
                error_msg = f"Failed to enable service: {str(e)}"
                logger.error(error_msg)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def disable_service(self, job_id: str, request: EnableDisableRequest) -> Dict[str, Any]:
        """Disable a service without removing it"""
        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Disabling service")

            try:
                # Disable Nginx site
                await self.nginx_service.disable_site(request.host)
                await self.nginx_service.reload()

                # Update service state
                service_state = await self._get_service_state(session, request.host)
                if service_state:
                    service_state.enabled = False
                    await session.commit()

                await self._update_job_status(
                    session, job_id, DBJobStatus.SUCCEEDED, "Service disabled successfully"
                )

                return {"success": True, "message": f"Service {request.host} disabled"}

            except Exception as e:
                error_msg = f"Failed to disable service: {str(e)}"
                logger.error(error_msg)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def rollback(self, job_id: str, request: RollbackRequest) -> Dict[str, Any]:
        """Rollback service to previous version"""
        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Starting rollback")

            try:
                service_state = await self._get_service_state(session, request.host)
                if not service_state:
                    raise ValueError(f"Service not found: {request.host}")

                target_version = request.target_version or service_state.previous_version
                if not target_version:
                    raise ValueError("No target version available for rollback")

                # Perform deployment to target version
                deploy_request = DeployRequest(
                    host=request.host,
                    version=target_version,
                    zero_downtime=True,
                    rollback_on_failure=False,
                )

                result = await self._blue_green_deploy(session, job_id, deploy_request, service_state)

                if result.get("success"):
                    await self._update_job_status(
                        session, job_id, DBJobStatus.SUCCEEDED,
                        f"Rollback completed to version {target_version}"
                    )

                return result

            except Exception as e:
                error_msg = f"Rollback failed: {str(e)}"
                logger.error(error_msg)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def rotate_secrets(self, job_id: str, request: RotateSecretsRequest) -> Dict[str, Any]:
        """Rotate secrets for a service"""
        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Rotating secrets")

            try:
                service_state = await self._get_service_state(session, request.host)
                if not service_state:
                    raise ValueError(f"Service not found: {request.host}")

                # Rotate secrets
                rotated_secrets = self.secrets_service.rotate_service_secrets(
                    service_state.service, request.host, request.secrets
                )

                if rotated_secrets and request.restart_service:
                    # Recreate .env file
                    all_secrets = self.secrets_service.get_service_secrets(
                        service_state.service, request.host
                    )
                    env_path = await self._create_env_file(
                        request.host, service_state.service, all_secrets
                    )

                    # Restart container
                    if service_state.container_id:
                        await self.docker_service.stop_container(service_state.container_id)
                        await self.docker_service.start_container(service_state.container_id)

                        # Health check
                        await self.health_service.wait_for_service_health(
                            "127.0.0.1", service_state.port, max_wait_time=60
                        )

                await self._update_job_status(
                    session, job_id, DBJobStatus.SUCCEEDED,
                    f"Rotated {len(rotated_secrets)} secrets"
                )

                return {
                    "success": True,
                    "rotated_secrets": list(rotated_secrets.keys()),
                    "restart_performed": request.restart_service,
                }

            except Exception as e:
                error_msg = f"Secret rotation failed: {str(e)}"
                logger.error(error_msg)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    async def deprovision(self, job_id: str, request: DeprovisionRequest) -> Dict[str, Any]:
        """Completely remove a service"""
        async with AsyncSessionLocal() as session:
            await self._update_job_status(session, job_id, DBJobStatus.RUNNING, "Starting deprovisioning")

            try:
                service_state = await self._get_service_state(session, request.host)

                removed_items = []

                # Create backup if requested
                if request.backup and service_state:
                    backup_result = await self._create_service_backup(service_state)
                    if backup_result:
                        removed_items.append(f"backup_created: {backup_result}")

                # Stop and remove container
                if service_state and service_state.container_id:
                    await self.docker_service.stop_container(service_state.container_id)
                    await self.docker_service.remove_container(
                        service_state.container_id,
                        remove_volumes=request.purge
                    )
                    removed_items.append("container_removed")

                # Remove Nginx configuration
                await self.nginx_service.remove_site(request.host)
                await self.nginx_service.reload()
                removed_items.append("nginx_config_removed")

                # Revoke TLS certificate
                tls_result = await self.tls_service.revoke_certificate(request.host)
                if tls_result.get("success"):
                    removed_items.append("tls_certificate_revoked")

                # Remove secrets
                if request.purge:
                    service_secrets = self.secrets_service.get_service_secrets(
                        service_state.service if service_state else "unknown", request.host
                    )
                    for secret_name in service_secrets.keys():
                        self.secrets_service.delete_secret(f"{request.host}_{secret_name}")
                    removed_items.append("secrets_removed")

                # Remove service state
                if service_state:
                    await session.delete(service_state)
                    await session.commit()
                    removed_items.append("service_state_removed")

                await self._update_job_status(
                    session, job_id, DBJobStatus.SUCCEEDED,
                    f"Deprovisioning completed: {', '.join(removed_items)}"
                )

                return {
                    "success": True,
                    "removed_items": removed_items,
                    "purged": request.purge,
                }

            except Exception as e:
                error_msg = f"Deprovisioning failed: {str(e)}"
                logger.error(error_msg)
                await self._update_job_status(session, job_id, DBJobStatus.FAILED, error_msg)
                return {"success": False, "error": error_msg}

    # Helper methods continue in next part due to length...