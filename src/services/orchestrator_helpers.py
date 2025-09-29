"""
Helper methods for the Orchestrator Service
This file contains the private helper methods to keep the main orchestrator file manageable.
"""

import asyncio
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from src.config import settings
from src.database import Job, JobStatus as DBJobStatus, ServiceState
from src.schemas import DeployRequest
from src.logging_config import get_logger

logger = get_logger(__name__)


class OrchestratorHelpers:
    """Helper methods for the OrchestratorService"""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator

    async def _update_job_status(
        self,
        session: AsyncSession,
        job_id: str,
        status: DBJobStatus,
        message: str = None,
        artifacts: Dict[str, Any] = None,
    ):
        """Update job status in database"""
        result = await session.execute(select(Job).where(Job.id == job_id))
        job = result.scalar_one_or_none()

        if job:
            job.status = status
            if status == DBJobStatus.RUNNING and not job.started_at:
                job.started_at = datetime.utcnow()
            elif status in [DBJobStatus.SUCCEEDED, DBJobStatus.FAILED, DBJobStatus.CANCELLED]:
                job.completed_at = datetime.utcnow()

            if message:
                job.result = {"message": message}
            if artifacts:
                job.artifacts = artifacts

            await session.commit()

    async def _update_job_logs(self, session: AsyncSession, job_id: str, log_message: str):
        """Append log message to job"""
        result = await session.execute(select(Job).where(Job.id == job_id))
        job = result.scalar_one_or_none()

        if job:
            timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            new_log = f"[{timestamp}] {log_message}\n"

            if job.logs:
                job.logs += new_log
            else:
                job.logs = new_log

            await session.commit()

    async def _get_service_state(self, session: AsyncSession, host: str) -> Optional[ServiceState]:
        """Get service state from database"""
        result = await session.execute(select(ServiceState).where(ServiceState.host == host))
        return result.scalar_one_or_none()

    async def _create_or_update_service_state(
        self,
        session: AsyncSession,
        host: str,
        service: str,
        version: str,
        container_id: str,
        port: int,
        secrets: Dict[str, str],
    ):
        """Create or update service state"""
        # Check if state exists
        service_state = await self._get_service_state(session, host)

        # Calculate env hash for change detection
        env_hash = hashlib.sha256(str(sorted(secrets.items())).encode()).hexdigest()

        if service_state:
            # Update existing
            service_state.version = version
            service_state.container_id = container_id
            service_state.port = port
            service_state.env_hash = env_hash
            service_state.last_deployed_at = datetime.utcnow()
            service_state.enabled = True
        else:
            # Create new
            service_state = ServiceState(
                host=host,
                service=service,
                version=version,
                container_id=container_id,
                port=port,
                env_hash=env_hash,
                enabled=True,
                provisioned_at=datetime.utcnow(),
                tls_enabled=True,  # Default to True, will be updated by TLS service
            )
            session.add(service_state)

        await session.commit()

    async def _create_env_file(self, host: str, service: str, secrets: Dict[str, str]) -> str:
        """Create .env file for service"""
        env_dir = settings.terra_base_path / service
        env_dir.mkdir(parents=True, exist_ok=True)

        env_file = env_dir / ".env"

        # Base environment variables
        env_vars = {
            "NODE_ENV": "production",
            "PORT": str(secrets.get("PORT", self._get_default_port(service))),
        }

        # Add database connection if needed
        if settings.mongodb_uri:
            env_vars["MONGODB_URI"] = settings.mongodb_uri

        # Add service-specific variables
        env_vars.update(self._get_service_env_vars(service, host))

        # Add user secrets
        env_vars.update(secrets)

        # Write .env file
        env_content = "\n".join([f"{key}={value}" for key, value in env_vars.items()])
        env_file.write_text(env_content)

        # Set secure permissions
        env_file.chmod(0o600)

        logger.info(f"Created .env file: {env_file}")
        return str(env_file)

    def _get_default_port(self, service: str) -> int:
        """Get default port for service"""
        port_mapping = {
            "frontend": 3000,
            "bff": 3001,
            "agent": 3002,
            "voice": 3003,
        }
        return port_mapping.get(service, 3000)

    def _get_service_env_vars(self, service: str, host: str) -> Dict[str, str]:
        """Get service-specific environment variables"""
        env_vars = {}

        if service == "bff":
            env_vars.update({
                "API_VERSION": "v1",
                "CORS_ORIGINS": f"https://{host},https://iaterradois.com",
            })
        elif service == "agent":
            env_vars.update({
                "PORTKEY_BASE_URL": settings.portkey_base_url,
                "AGENT_MODE": "production",
            })
        elif service == "voice":
            env_vars.update({
                "VOICE_PROVIDER": "vapi",
                "WEBHOOK_HOST": f"https://{host}",
            })
        elif service == "frontend":
            env_vars.update({
                "NEXT_PUBLIC_API_URL": "https://bff.iaterradois.com",
                "NEXT_PUBLIC_ENV": "production",
            })

        return env_vars

    async def _setup_docker_container(
        self, host: str, service: str, version: str, port: int, env_file: str
    ) -> str:
        """Setup Docker container for service"""
        # Ensure Docker network exists
        await self.orchestrator.docker_service.create_network(settings.docker_network)

        # Pull image
        image_name = f"{settings.docker_registry}/{service}"
        await self.orchestrator.docker_service.pull_image(image_name, version)

        # Container configuration
        container_name = f"{service}_{host.replace('.', '_')}"
        image_full = f"{image_name}:{version}"

        # Create container
        container_id = await self.orchestrator.docker_service.create_container(
            name=container_name,
            image=image_full,
            ports={f"{port}/tcp": port},
            environment={},  # Environment loaded from .env file
            volumes={
                env_file: {"bind": f"/app/.env", "mode": "ro"},
            },
            networks=[settings.docker_network],
            restart_policy={"Name": "unless-stopped"},
            labels={
                "orchestrator.host": host,
                "orchestrator.service": service,
                "orchestrator.version": version,
            },
        )

        if not container_id:
            raise RuntimeError(f"Failed to create container for {service}")

        # Start container
        await self.orchestrator.docker_service.start_container(container_id)

        return container_id

    async def _setup_mongodb(self, database: str, apply_indexes: bool) -> Dict[str, Any]:
        """Setup MongoDB for service"""
        if not settings.mongodb_uri:
            return {"success": False, "message": "MongoDB not configured"}

        try:
            # Validate connection
            validation_result = await self.orchestrator.mongo_service.validate_database_connection()
            if not validation_result.get("success"):
                return validation_result

            results = {"success": True, "operations": []}

            # Create indexes if requested
            if apply_indexes:
                index_result = await self.orchestrator.mongo_service.create_indexes(database)
                results["operations"].append(index_result)

                # Setup TTL
                ttl_result = await self.orchestrator.mongo_service.setup_ttl(database)
                results["operations"].append(ttl_result)

            return results

        except Exception as e:
            logger.error(f"MongoDB setup failed: {e}")
            return {"success": False, "error": str(e)}

    async def _blue_green_deploy(
        self, session: AsyncSession, job_id: str, request: DeployRequest, service_state: ServiceState
    ) -> Dict[str, Any]:
        """Perform blue-green deployment"""
        await self._update_job_logs(session, job_id, "Starting blue-green deployment")

        try:
            # Find available port for new container
            new_port = await self.orchestrator.health_service.find_available_port(
                settings.blue_green_port_range_start,
                settings.blue_green_port_range_end
            )

            if not new_port:
                raise RuntimeError("No available ports for blue-green deployment")

            # Get current secrets
            all_secrets = self.orchestrator.secrets_service.get_service_secrets(
                service_state.service, request.host
            )

            # Create new .env file
            new_env_path = await self._create_env_file(
                request.host, service_state.service, all_secrets
            )

            # Create new container (green)
            green_container_id = await self._setup_docker_container(
                request.host, service_state.service, request.version, new_port, new_env_path
            )

            await self._update_job_logs(session, job_id, f"Created green container: {green_container_id[:12]}")

            # Health check green container
            if not await self.orchestrator.health_service.wait_for_service_health(
                "127.0.0.1", new_port, max_wait_time=request.health_check_timeout
            ):
                # Cleanup on failure
                await self.orchestrator.docker_service.remove_container(green_container_id, force=True)
                raise RuntimeError("Green container health check failed")

            await self._update_job_logs(session, job_id, "Green container health check passed")

            # Update Nginx to point to new container
            await self.orchestrator.nginx_service.create_vhost(
                host=request.host,
                service=service_state.service,
                port=new_port,
                tls_enabled=service_state.tls_enabled,
            )

            await self.orchestrator.nginx_service.reload()
            await self._update_job_logs(session, job_id, "Updated Nginx configuration")

            # External health check
            if not await self.orchestrator.health_service.wait_for_service_health(
                request.host, 443 if service_state.tls_enabled else 80,
                path="/readyz", use_tls=service_state.tls_enabled, max_wait_time=30
            ):
                logger.warning("External health check failed during blue-green deployment")

            # Stop old container (blue)
            if service_state.container_id:
                await self.orchestrator.docker_service.stop_container(service_state.container_id)
                await self.orchestrator.docker_service.remove_container(service_state.container_id)
                await self._update_job_logs(session, job_id, f"Removed old container: {service_state.container_id[:12]}")

            return {
                "success": True,
                "new_container_id": green_container_id,
                "old_container_id": service_state.container_id,
                "new_port": new_port,
                "artifacts": {
                    "deployment_type": "blue_green",
                    "green_container": green_container_id,
                    "env_file": new_env_path,
                }
            }

        except Exception as e:
            logger.error(f"Blue-green deployment failed: {e}")
            # Attempt rollback if requested
            if request.rollback_on_failure:
                await self._update_job_logs(session, job_id, "Attempting rollback due to failure")
                # Rollback logic would go here
            raise

    async def _simple_deploy(
        self, session: AsyncSession, job_id: str, request: DeployRequest, service_state: ServiceState
    ) -> Dict[str, Any]:
        """Perform simple deployment with downtime"""
        await self._update_job_logs(session, job_id, "Starting simple deployment")

        try:
            # Stop current container
            if service_state.container_id:
                await self.orchestrator.docker_service.stop_container(service_state.container_id)
                await self.orchestrator.docker_service.remove_container(service_state.container_id)

            # Get secrets
            all_secrets = self.orchestrator.secrets_service.get_service_secrets(
                service_state.service, request.host
            )

            # Create new .env file
            env_path = await self._create_env_file(
                request.host, service_state.service, all_secrets
            )

            # Create new container
            new_container_id = await self._setup_docker_container(
                request.host, service_state.service, request.version, service_state.port, env_path
            )

            # Health check
            if not await self.orchestrator.health_service.wait_for_service_health(
                "127.0.0.1", service_state.port, max_wait_time=request.health_check_timeout
            ):
                raise RuntimeError("Health check failed after deployment")

            return {
                "success": True,
                "new_container_id": new_container_id,
                "old_container_id": service_state.container_id,
                "artifacts": {
                    "deployment_type": "simple",
                    "container": new_container_id,
                    "env_file": env_path,
                }
            }

        except Exception as e:
            logger.error(f"Simple deployment failed: {e}")
            raise

    async def _create_service_backup(self, service_state: ServiceState) -> Optional[str]:
        """Create backup of service configuration and data"""
        try:
            backup_dir = settings.base_path / "backups" / f"{service_state.host}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
            backup_dir.mkdir(parents=True, exist_ok=True)

            # Backup .env file
            env_file = settings.terra_base_path / service_state.service / ".env"
            if env_file.exists():
                import shutil
                shutil.copy2(env_file, backup_dir / ".env")

            # Backup container logs
            if service_state.container_id:
                logs = await self.orchestrator.docker_service.get_container_logs(service_state.container_id)
                if logs:
                    (backup_dir / "container.log").write_text(logs)

            # Create backup manifest
            manifest = {
                "host": service_state.host,
                "service": service_state.service,
                "version": service_state.version,
                "container_id": service_state.container_id,
                "backup_time": datetime.utcnow().isoformat(),
            }

            import json
            (backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

            logger.info(f"Created service backup: {backup_dir}")
            return str(backup_dir)

        except Exception as e:
            logger.error(f"Failed to create service backup: {e}")
            return None