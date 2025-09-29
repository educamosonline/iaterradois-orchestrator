import asyncio
import socket
from typing import List, Optional, Tuple
import dns.resolver
import dns.asyncresolver

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class DNSService:
    """Service for DNS validation and checks"""

    def __init__(self):
        self.resolver = dns.asyncresolver.Resolver()
        self.resolver.timeout = 5.0
        self.resolver.lifetime = 10.0

    async def validate_host(self, host: str, force: bool = False) -> Tuple[bool, str]:
        """
        Validate that a host points to this server

        Args:
            host: The hostname to validate
            force: If true, skip DNS validation

        Returns:
            Tuple of (valid, message)
        """
        if force:
            logger.warning(f"Forcing DNS validation bypass for {host}")
            return True, "DNS validation bypassed (force=true)"

        try:
            # Get server's IP addresses
            server_ips = await self._get_server_ips()
            logger.debug(f"Server IPs: {server_ips}")

            # Resolve the host
            answers = await self.resolver.resolve(host, 'A')
            host_ips = [rdata.address for rdata in answers]
            logger.debug(f"Host {host} resolves to: {host_ips}")

            # Check if any host IP matches server IP
            matching_ips = set(host_ips) & set(server_ips)
            if matching_ips:
                logger.info(f"DNS validation successful for {host}: {matching_ips}")
                return True, f"Host {host} points to server IP(s): {matching_ips}"
            else:
                logger.warning(f"DNS validation failed for {host}: no matching IPs")
                return False, f"Host {host} does not point to this server. Host IPs: {host_ips}, Server IPs: {server_ips}"

        except dns.resolver.NXDOMAIN:
            return False, f"Host {host} does not exist"
        except dns.resolver.NoAnswer:
            return False, f"No DNS answer for {host}"
        except Exception as e:
            logger.error(f"DNS validation error for {host}: {e}")
            return False, f"DNS validation error: {str(e)}"

    async def check_propagation(self, host: str, expected_ip: Optional[str] = None) -> bool:
        """
        Check if DNS has propagated to major nameservers

        Args:
            host: The hostname to check
            expected_ip: Expected IP address (if None, uses server IP)

        Returns:
            True if propagated to at least 75% of nameservers
        """
        nameservers = [
            "8.8.8.8",  # Google
            "1.1.1.1",  # Cloudflare
            "208.67.222.222",  # OpenDNS
            "9.9.9.9",  # Quad9
        ]

        if not expected_ip:
            server_ips = await self._get_server_ips()
            expected_ip = server_ips[0] if server_ips else None

        if not expected_ip:
            logger.error("Cannot determine expected IP for propagation check")
            return False

        successful_checks = 0
        for ns in nameservers:
            try:
                resolver = dns.asyncresolver.Resolver()
                resolver.nameservers = [ns]
                resolver.timeout = 3.0
                answers = await resolver.resolve(host, 'A')
                resolved_ips = [rdata.address for rdata in answers]

                if expected_ip in resolved_ips:
                    successful_checks += 1
                    logger.debug(f"DNS propagated to {ns}: {host} -> {resolved_ips}")
                else:
                    logger.debug(f"DNS not propagated to {ns}: {host} -> {resolved_ips}")

            except Exception as e:
                logger.debug(f"Failed to check propagation with {ns}: {e}")

        propagation_percentage = (successful_checks / len(nameservers)) * 100
        logger.info(f"DNS propagation for {host}: {propagation_percentage}% ({successful_checks}/{len(nameservers)})")

        return propagation_percentage >= 75

    async def wait_for_propagation(self, host: str, timeout: int = 300, check_interval: int = 10) -> bool:
        """
        Wait for DNS propagation

        Args:
            host: The hostname to wait for
            timeout: Maximum time to wait in seconds
            check_interval: Interval between checks in seconds

        Returns:
            True if propagated within timeout
        """
        logger.info(f"Waiting for DNS propagation for {host} (timeout: {timeout}s)")

        start_time = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start_time < timeout:
            if await self.check_propagation(host):
                logger.info(f"DNS propagated for {host}")
                return True

            await asyncio.sleep(check_interval)

        logger.warning(f"DNS propagation timeout for {host}")
        return False

    async def _get_server_ips(self) -> List[str]:
        """Get the server's IP addresses"""
        ips = []

        try:
            # Get hostname
            hostname = socket.gethostname()

            # Get all IPs for the hostname
            addr_info = socket.getaddrinfo(hostname, None)
            for info in addr_info:
                ip = info[4][0]
                # Filter out IPv6 and localhost
                if ':' not in ip and not ip.startswith('127.'):
                    ips.append(ip)

            # Also try to get external IP
            try:
                # Use a DNS query to get external IP
                resolver = dns.asyncresolver.Resolver()
                resolver.nameservers = ["208.67.222.222"]  # OpenDNS
                answers = await resolver.resolve("myip.opendns.com", "A")
                for rdata in answers:
                    external_ip = rdata.address
                    if external_ip not in ips:
                        ips.append(external_ip)
            except Exception:
                pass

            # Remove duplicates while preserving order
            seen = set()
            unique_ips = []
            for ip in ips:
                if ip not in seen:
                    seen.add(ip)
                    unique_ips.append(ip)

            return unique_ips

        except Exception as e:
            logger.error(f"Failed to get server IPs: {e}")
            return []

    async def create_dns_record(self, host: str, record_type: str = "A", value: Optional[str] = None) -> bool:
        """
        Create DNS record (placeholder - requires DNS provider integration)

        Args:
            host: The hostname
            record_type: Type of DNS record (A, CNAME, etc.)
            value: Record value

        Returns:
            True if successful
        """
        logger.warning(f"DNS record creation not implemented. Manual creation required for {host}")
        # TODO: Integrate with DNS provider API (Cloudflare, Route53, etc.)
        return False