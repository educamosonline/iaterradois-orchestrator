import asyncio
import aiohttp
from typing import Dict, Optional, Any, List
from datetime import datetime, timedelta
import socket

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class HealthService:
    """Service for health checking containers and services"""

    def __init__(self):
        self.timeout = settings.health_check_timeout
        self.interval = settings.health_check_interval
        self.max_retries = settings.health_check_max_retries

    async def check_service_health(
        self,
        host: str,
        port: int,
        path: str = "/healthz",
        use_tls: bool = True,
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Check service health via HTTP endpoint

        Args:
            host: Service hostname
            port: Service port
            path: Health check path
            use_tls: Use HTTPS
            timeout: Request timeout

        Returns:
            Health check result
        """
        timeout = timeout or self.timeout
        protocol = "https" if use_tls else "http"
        url = f"{protocol}://{host}:{port}{path}"

        logger.debug(f"Checking health: {url}")

        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as session:
                start_time = datetime.utcnow()

                async with session.get(url, ssl=False if not use_tls else None) as response:
                    end_time = datetime.utcnow()
                    response_time = (end_time - start_time).total_seconds()

                    # Get response data
                    try:
                        data = await response.json()
                    except:
                        data = await response.text()

                    result = {
                        "url": url,
                        "status_code": response.status,
                        "response_time_ms": int(response_time * 1000),
                        "healthy": response.status == 200,
                        "timestamp": datetime.utcnow().isoformat(),
                        "data": data,
                        "headers": dict(response.headers),
                    }

                    if response.status == 200:
                        logger.debug(f"Health check passed: {url}")
                    else:
                        logger.warning(f"Health check failed: {url} - HTTP {response.status}")

                    return result

        except asyncio.TimeoutError:
            logger.warning(f"Health check timeout: {url}")
            return {
                "url": url,
                "healthy": False,
                "error": "timeout",
                "timestamp": datetime.utcnow().isoformat(),
            }

        except Exception as e:
            logger.error(f"Health check error: {url} - {e}")
            return {
                "url": url,
                "healthy": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat(),
            }

    async def check_internal_health(
        self,
        port: int,
        path: str = "/healthz",
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check internal service health (localhost)"""
        return await self.check_service_health(
            host="127.0.0.1",
            port=port,
            path=path,
            use_tls=False,
            timeout=timeout,
        )

    async def check_external_health(
        self,
        host: str,
        path: str = "/readyz",
        timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Check external service health (via HTTPS)"""
        return await self.check_service_health(
            host=host,
            port=443,
            path=path,
            use_tls=True,
            timeout=timeout,
        )

    async def wait_for_service_health(
        self,
        host: str,
        port: int,
        path: str = "/healthz",
        use_tls: bool = False,
        max_wait_time: int = 120,
        check_interval: Optional[int] = None,
    ) -> bool:
        """
        Wait for service to become healthy

        Args:
            host: Service hostname
            port: Service port
            path: Health check path
            use_tls: Use HTTPS
            max_wait_time: Maximum time to wait in seconds
            check_interval: Interval between checks

        Returns:
            True if service became healthy, False if timeout
        """
        check_interval = check_interval or self.interval
        start_time = datetime.utcnow()
        attempt = 0

        logger.info(f"Waiting for service health: {host}:{port}{path}")

        while (datetime.utcnow() - start_time).total_seconds() < max_wait_time:
            attempt += 1

            result = await self.check_service_health(
                host=host,
                port=port,
                path=path,
                use_tls=use_tls,
            )

            if result.get("healthy"):
                logger.info(f"Service became healthy after {attempt} attempts: {host}:{port}")
                return True

            logger.debug(f"Health check attempt {attempt} failed, retrying in {check_interval}s")
            await asyncio.sleep(check_interval)

        logger.warning(f"Service health timeout after {max_wait_time}s: {host}:{port}")
        return False

    async def check_port_availability(self, port: int, host: str = "127.0.0.1") -> bool:
        """Check if port is available (not in use)"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex((host, port))
            sock.close()

            # Port is in use if connection succeeded
            available = result != 0
            logger.debug(f"Port {port} availability check: {'available' if available else 'in use'}")
            return available

        except Exception as e:
            logger.error(f"Port availability check failed for {port}: {e}")
            return False

    async def find_available_port(self, start_port: int = 4000, end_port: int = 4999) -> Optional[int]:
        """Find an available port in the given range"""
        for port in range(start_port, end_port + 1):
            if await self.check_port_availability(port):
                logger.info(f"Found available port: {port}")
                return port

        logger.warning(f"No available ports found in range {start_port}-{end_port}")
        return None

    async def comprehensive_health_check(
        self,
        host: str,
        internal_port: int,
        external_check: bool = True,
    ) -> Dict[str, Any]:
        """
        Perform comprehensive health check (internal + external)

        Args:
            host: Service hostname
            internal_port: Internal service port
            external_check: Whether to perform external HTTPS check

        Returns:
            Comprehensive health check results
        """
        results = {
            "host": host,
            "timestamp": datetime.utcnow().isoformat(),
            "overall_healthy": False,
            "checks": {},
        }

        # Internal health check
        logger.debug(f"Performing internal health check: {host}:{internal_port}")
        internal_result = await self.check_internal_health(internal_port)
        results["checks"]["internal"] = internal_result

        # External health check (via Nginx proxy)
        if external_check:
            logger.debug(f"Performing external health check: {host}")
            external_result = await self.check_external_health(host)
            results["checks"]["external"] = external_result

            # Overall health is healthy if both checks pass
            results["overall_healthy"] = (
                internal_result.get("healthy", False) and
                external_result.get("healthy", False)
            )
        else:
            # Only internal check
            results["overall_healthy"] = internal_result.get("healthy", False)

        logger.info(f"Comprehensive health check for {host}: {'HEALTHY' if results['overall_healthy'] else 'UNHEALTHY'}")
        return results

    async def monitor_service_health(
        self,
        host: str,
        internal_port: int,
        monitoring_duration: int = 300,  # 5 minutes
        check_frequency: int = 30,       # Every 30 seconds
    ) -> Dict[str, Any]:
        """
        Monitor service health over time

        Args:
            host: Service hostname
            internal_port: Internal service port
            monitoring_duration: How long to monitor (seconds)
            check_frequency: How often to check (seconds)

        Returns:
            Monitoring results with statistics
        """
        logger.info(f"Starting health monitoring for {host} (duration: {monitoring_duration}s)")

        start_time = datetime.utcnow()
        checks = []
        healthy_count = 0
        total_checks = 0

        while (datetime.utcnow() - start_time).total_seconds() < monitoring_duration:
            check_result = await self.comprehensive_health_check(host, internal_port)
            checks.append(check_result)

            total_checks += 1
            if check_result.get("overall_healthy"):
                healthy_count += 1

            await asyncio.sleep(check_frequency)

        # Calculate statistics
        health_percentage = (healthy_count / total_checks * 100) if total_checks > 0 else 0

        # Calculate average response times
        avg_internal_response_time = 0
        avg_external_response_time = 0

        if checks:
            internal_times = [
                c["checks"]["internal"].get("response_time_ms", 0)
                for c in checks
                if c["checks"]["internal"].get("response_time_ms")
            ]
            external_times = [
                c["checks"]["external"].get("response_time_ms", 0)
                for c in checks
                if "external" in c["checks"] and c["checks"]["external"].get("response_time_ms")
            ]

            avg_internal_response_time = sum(internal_times) / len(internal_times) if internal_times else 0
            avg_external_response_time = sum(external_times) / len(external_times) if external_times else 0

        monitoring_result = {
            "host": host,
            "monitoring_duration": monitoring_duration,
            "total_checks": total_checks,
            "healthy_checks": healthy_count,
            "health_percentage": health_percentage,
            "avg_internal_response_time_ms": int(avg_internal_response_time),
            "avg_external_response_time_ms": int(avg_external_response_time),
            "start_time": start_time.isoformat(),
            "end_time": datetime.utcnow().isoformat(),
            "detailed_checks": checks,
        }

        logger.info(f"Health monitoring completed for {host}: {health_percentage:.1f}% healthy")
        return monitoring_result

    async def batch_health_check(self, services: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Perform health checks on multiple services concurrently

        Args:
            services: List of service configurations
                     [{"host": "...", "port": ..., "external": True}, ...]

        Returns:
            Batch health check results
        """
        logger.info(f"Starting batch health check for {len(services)} services")

        tasks = []
        for service in services:
            task = self.comprehensive_health_check(
                host=service["host"],
                internal_port=service["port"],
                external_check=service.get("external", True),
            )
            tasks.append(task)

        # Run all checks concurrently
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Process results
        healthy_services = 0
        failed_checks = []

        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                failed_checks.append({
                    "service": services[i],
                    "error": str(result),
                })
            else:
                processed_results.append(result)
                if result.get("overall_healthy"):
                    healthy_services += 1

        batch_result = {
            "total_services": len(services),
            "healthy_services": healthy_services,
            "failed_checks": len(failed_checks),
            "health_percentage": (healthy_services / len(services) * 100) if services else 0,
            "timestamp": datetime.utcnow().isoformat(),
            "results": processed_results,
            "errors": failed_checks,
        }

        logger.info(f"Batch health check completed: {healthy_services}/{len(services)} services healthy")
        return batch_result