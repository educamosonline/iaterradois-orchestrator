import asyncio
import docker
from docker.errors import DockerException, NotFound, APIError
from typing import Dict, List, Optional, Any
import json
from pathlib import Path

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class DockerService:
    """Service for managing Docker containers and images"""

    def __init__(self):
        try:
            self.client = docker.from_env()
            self.async_client = docker.AsyncDockerClient()
        except DockerException as e:
            logger.error(f"Failed to initialize Docker client: {e}")
            self.client = None
            self.async_client = None

    async def ping(self) -> bool:
        """Check if Docker daemon is accessible"""
        try:
            self.client.ping()
            return True
        except Exception as e:
            logger.error(f"Docker ping failed: {e}")
            return False

    async def pull_image(self, image: str, tag: str = "latest") -> bool:
        """Pull Docker image"""
        image_name = f"{image}:{tag}"
        logger.info(f"Pulling Docker image: {image_name}")

        try:
            self.client.images.pull(image, tag=tag)
            logger.info(f"Successfully pulled image: {image_name}")
            return True
        except Exception as e:
            logger.error(f"Failed to pull image {image_name}: {e}")
            return False

    async def create_container(
        self,
        name: str,
        image: str,
        ports: Optional[Dict[str, Any]] = None,
        environment: Optional[Dict[str, str]] = None,
        volumes: Optional[Dict[str, Dict[str, str]]] = None,
        networks: Optional[List[str]] = None,
        restart_policy: Dict[str, Any] = None,
        labels: Optional[Dict[str, str]] = None,
        **kwargs
    ) -> Optional[str]:
        """
        Create a Docker container

        Args:
            name: Container name
            image: Image name with tag
            ports: Port mapping (e.g., {'3000/tcp': 3000})
            environment: Environment variables
            volumes: Volume mapping
            networks: List of networks to attach
            restart_policy: Restart policy configuration
            labels: Container labels
            **kwargs: Additional Docker parameters

        Returns:
            Container ID if successful, None otherwise
        """
        try:
            # Prepare container configuration
            config = {
                "name": name,
                "image": image,
                "detach": True,
                "environment": environment or {},
                "ports": ports or {},
                "volumes": volumes or {},
                "restart_policy": restart_policy or {"Name": "unless-stopped"},
                "labels": labels or {},
                **kwargs
            }

            # Create container
            container = self.client.containers.create(**config)

            # Attach to networks
            if networks:
                for network in networks:
                    try:
                        net = self.client.networks.get(network)
                        net.connect(container)
                    except NotFound:
                        logger.warning(f"Network {network} not found, creating...")
                        net = self.client.networks.create(network, driver="bridge")
                        net.connect(container)

            logger.info(f"Created container: {name} ({container.id[:12]})")
            return container.id

        except Exception as e:
            logger.error(f"Failed to create container {name}: {e}")
            return None

    async def start_container(self, container_id: str) -> bool:
        """Start a container"""
        try:
            container = self.client.containers.get(container_id)
            container.start()
            logger.info(f"Started container: {container_id[:12]}")
            return True
        except NotFound:
            logger.error(f"Container not found: {container_id}")
            return False
        except Exception as e:
            logger.error(f"Failed to start container {container_id}: {e}")
            return False

    async def stop_container(self, container_id: str, timeout: int = 10) -> bool:
        """Stop a container"""
        try:
            container = self.client.containers.get(container_id)
            container.stop(timeout=timeout)
            logger.info(f"Stopped container: {container_id[:12]}")
            return True
        except NotFound:
            logger.error(f"Container not found: {container_id}")
            return False
        except Exception as e:
            logger.error(f"Failed to stop container {container_id}: {e}")
            return False

    async def remove_container(self, container_id: str, force: bool = False, remove_volumes: bool = False) -> bool:
        """Remove a container"""
        try:
            container = self.client.containers.get(container_id)
            container.remove(force=force, v=remove_volumes)
            logger.info(f"Removed container: {container_id[:12]}")
            return True
        except NotFound:
            logger.warning(f"Container not found: {container_id}")
            return True  # Already removed
        except Exception as e:
            logger.error(f"Failed to remove container {container_id}: {e}")
            return False

    async def get_container_info(self, container_id: str) -> Optional[Dict[str, Any]]:
        """Get container information"""
        try:
            container = self.client.containers.get(container_id)
            return {
                "id": container.id,
                "name": container.name,
                "status": container.status,
                "image": container.image.tags[0] if container.image.tags else None,
                "ports": container.ports,
                "labels": container.labels,
                "created": container.attrs.get("Created"),
            }
        except NotFound:
            logger.error(f"Container not found: {container_id}")
            return None
        except Exception as e:
            logger.error(f"Failed to get container info {container_id}: {e}")
            return None

    async def get_container_logs(
        self, container_id: str, tail: int = 100, since: Optional[str] = None
    ) -> Optional[str]:
        """Get container logs"""
        try:
            container = self.client.containers.get(container_id)
            logs = container.logs(
                tail=tail,
                since=since,
                timestamps=True,
                stderr=True,
                stdout=True,
            )
            return logs.decode("utf-8")
        except Exception as e:
            logger.error(f"Failed to get container logs {container_id}: {e}")
            return None

    async def exec_in_container(self, container_id: str, command: List[str]) -> Optional[str]:
        """Execute command in container"""
        try:
            container = self.client.containers.get(container_id)
            result = container.exec_run(command, stderr=True, stdout=True)
            return result.output.decode("utf-8")
        except Exception as e:
            logger.error(f"Failed to exec in container {container_id}: {e}")
            return None

    async def list_containers(self, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """List containers with optional filters"""
        try:
            containers = self.client.containers.list(all=True, filters=filters or {})
            return [
                {
                    "id": c.id,
                    "name": c.name,
                    "status": c.status,
                    "image": c.image.tags[0] if c.image.tags else None,
                    "labels": c.labels,
                }
                for c in containers
            ]
        except Exception as e:
            logger.error(f"Failed to list containers: {e}")
            return []

    async def create_network(self, name: str, driver: str = "bridge") -> bool:
        """Create Docker network"""
        try:
            self.client.networks.create(name, driver=driver)
            logger.info(f"Created network: {name}")
            return True
        except APIError as e:
            if "already exists" in str(e):
                logger.info(f"Network already exists: {name}")
                return True
            logger.error(f"Failed to create network {name}: {e}")
            return False
        except Exception as e:
            logger.error(f"Failed to create network {name}: {e}")
            return False

    async def remove_network(self, name: str) -> bool:
        """Remove Docker network"""
        try:
            network = self.client.networks.get(name)
            network.remove()
            logger.info(f"Removed network: {name}")
            return True
        except NotFound:
            logger.warning(f"Network not found: {name}")
            return True
        except Exception as e:
            logger.error(f"Failed to remove network {name}: {e}")
            return False

    async def build_image(
        self,
        path: str,
        tag: str,
        dockerfile: str = "Dockerfile",
        buildargs: Optional[Dict[str, str]] = None
    ) -> bool:
        """Build Docker image from Dockerfile"""
        try:
            image, logs = self.client.images.build(
                path=path,
                tag=tag,
                dockerfile=dockerfile,
                buildargs=buildargs or {},
                rm=True,
            )

            for log in logs:
                if "stream" in log:
                    logger.debug(log["stream"].strip())

            logger.info(f"Built image: {tag}")
            return True

        except Exception as e:
            logger.error(f"Failed to build image {tag}: {e}")
            return False

    async def container_health_check(self, container_id: str) -> Optional[str]:
        """Check container health status"""
        try:
            container = self.client.containers.get(container_id)
            if "Health" in container.attrs["State"]:
                return container.attrs["State"]["Health"]["Status"]
            return "no_health_check"
        except Exception as e:
            logger.error(f"Failed to check container health {container_id}: {e}")
            return None

    async def wait_for_container_health(
        self, container_id: str, timeout: int = 60, interval: int = 2
    ) -> bool:
        """Wait for container to become healthy"""
        elapsed = 0
        while elapsed < timeout:
            health = await self.container_health_check(container_id)
            if health == "healthy":
                logger.info(f"Container {container_id[:12]} is healthy")
                return True
            elif health == "unhealthy":
                logger.error(f"Container {container_id[:12]} is unhealthy")
                return False

            await asyncio.sleep(interval)
            elapsed += interval

        logger.warning(f"Timeout waiting for container {container_id[:12]} to become healthy")
        return False