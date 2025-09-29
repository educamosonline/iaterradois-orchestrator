import asyncio
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, Any, List
import ssl
import socket
from cryptography import x509
from cryptography.hazmat.backends import default_backend

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class TLSService:
    """Service for managing TLS certificates with Let's Encrypt"""

    def __init__(self):
        self.certbot_webroot = settings.certbot_webroot
        self.letsencrypt_path = settings.letsencrypt_path
        self.email = settings.letsencrypt_email
        self.staging = settings.letsencrypt_staging

        # Ensure directories exist
        self.certbot_webroot.mkdir(parents=True, exist_ok=True)
        self.letsencrypt_path.mkdir(parents=True, exist_ok=True)

    async def obtain_certificate(
        self,
        domain: str,
        challenge_type: str = "http-01",
        force_renewal: bool = False,
        wildcard: bool = False,
    ) -> Dict[str, Any]:
        """
        Obtain SSL certificate using Let's Encrypt

        Args:
            domain: Domain name for the certificate
            challenge_type: Challenge type (http-01 or dns-01)
            force_renewal: Force certificate renewal
            wildcard: Request wildcard certificate

        Returns:
            Dictionary with certificate information and status
        """
        logger.info(f"Obtaining certificate for {domain}")

        # Check if certificate already exists and is valid
        if not force_renewal:
            cert_info = await self.get_certificate_info(domain)
            if cert_info and cert_info.get("valid", False):
                days_until_expiry = cert_info.get("days_until_expiry", 0)
                if days_until_expiry > settings.tls_renewal_days:
                    logger.info(f"Certificate for {domain} is still valid for {days_until_expiry} days")
                    return {
                        "success": True,
                        "message": "Certificate already valid",
                        "certificate_path": cert_info.get("cert_path"),
                        "key_path": cert_info.get("key_path"),
                        "expires_at": cert_info.get("expires_at"),
                    }

        # Build certbot command
        cmd = await self._build_certbot_command(domain, challenge_type, force_renewal, wildcard)

        try:
            # Run certbot
            result = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout, stderr = await result.communicate()
            output = stdout.decode() + stderr.decode()

            if result.returncode == 0:
                logger.info(f"Successfully obtained certificate for {domain}")

                # Get certificate information
                cert_info = await self.get_certificate_info(domain)
                return {
                    "success": True,
                    "message": "Certificate obtained successfully",
                    "certificate_path": cert_info.get("cert_path") if cert_info else None,
                    "key_path": cert_info.get("key_path") if cert_info else None,
                    "expires_at": cert_info.get("expires_at") if cert_info else None,
                    "output": output,
                }
            else:
                logger.error(f"Failed to obtain certificate for {domain}: {output}")
                return {
                    "success": False,
                    "message": f"Certbot failed with code {result.returncode}",
                    "output": output,
                }

        except Exception as e:
            logger.error(f"Error running certbot for {domain}: {e}")
            return {
                "success": False,
                "message": f"Error running certbot: {str(e)}",
            }

    async def renew_certificate(self, domain: str) -> Dict[str, Any]:
        """Renew a specific certificate"""
        logger.info(f"Renewing certificate for {domain}")

        cmd = [
            "certbot", "renew",
            "--cert-name", domain,
            "--non-interactive",
        ]

        if self.staging:
            cmd.append("--staging")

        try:
            result = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout, stderr = await result.communicate()
            output = stdout.decode() + stderr.decode()

            if result.returncode == 0:
                logger.info(f"Successfully renewed certificate for {domain}")
                cert_info = await self.get_certificate_info(domain)
                return {
                    "success": True,
                    "message": "Certificate renewed successfully",
                    "expires_at": cert_info.get("expires_at") if cert_info else None,
                    "output": output,
                }
            else:
                logger.error(f"Failed to renew certificate for {domain}: {output}")
                return {
                    "success": False,
                    "message": f"Renewal failed with code {result.returncode}",
                    "output": output,
                }

        except Exception as e:
            logger.error(f"Error renewing certificate for {domain}: {e}")
            return {
                "success": False,
                "message": f"Error renewing certificate: {str(e)}",
            }

    async def revoke_certificate(self, domain: str) -> Dict[str, Any]:
        """Revoke a certificate"""
        logger.info(f"Revoking certificate for {domain}")

        cert_path = self.letsencrypt_path / "live" / domain / "cert.pem"
        if not cert_path.exists():
            return {
                "success": False,
                "message": "Certificate not found",
            }

        cmd = [
            "certbot", "revoke",
            "--cert-path", str(cert_path),
            "--non-interactive",
        ]

        if self.staging:
            cmd.append("--staging")

        try:
            result = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout, stderr = await result.communicate()
            output = stdout.decode() + stderr.decode()

            if result.returncode == 0:
                logger.info(f"Successfully revoked certificate for {domain}")
                return {
                    "success": True,
                    "message": "Certificate revoked successfully",
                    "output": output,
                }
            else:
                logger.error(f"Failed to revoke certificate for {domain}: {output}")
                return {
                    "success": False,
                    "message": f"Revocation failed with code {result.returncode}",
                    "output": output,
                }

        except Exception as e:
            logger.error(f"Error revoking certificate for {domain}: {e}")
            return {
                "success": False,
                "message": f"Error revoking certificate: {str(e)}",
            }

    async def get_certificate_info(self, domain: str) -> Optional[Dict[str, Any]]:
        """Get certificate information"""
        cert_path = self.letsencrypt_path / "live" / domain / "cert.pem"
        key_path = self.letsencrypt_path / "live" / domain / "privkey.pem"
        fullchain_path = self.letsencrypt_path / "live" / domain / "fullchain.pem"

        if not cert_path.exists():
            return None

        try:
            # Read certificate
            with open(cert_path, "rb") as f:
                cert_data = f.read()

            cert = x509.load_pem_x509_certificate(cert_data, default_backend())

            # Extract information
            subject = cert.subject.rfc4514_string()
            issuer = cert.issuer.rfc4514_string()
            not_before = cert.not_valid_before
            not_after = cert.not_valid_after

            # Calculate days until expiry
            now = datetime.utcnow()
            days_until_expiry = (not_after - now).days

            # Check if certificate is valid
            is_valid = now >= not_before and now <= not_after

            return {
                "domain": domain,
                "subject": subject,
                "issuer": issuer,
                "not_before": not_before,
                "not_after": not_after,
                "expires_at": not_after.isoformat(),
                "days_until_expiry": days_until_expiry,
                "valid": is_valid,
                "cert_path": str(cert_path),
                "key_path": str(key_path),
                "fullchain_path": str(fullchain_path),
            }

        except Exception as e:
            logger.error(f"Error reading certificate for {domain}: {e}")
            return None

    async def list_certificates(self) -> List[Dict[str, Any]]:
        """List all certificates"""
        live_path = self.letsencrypt_path / "live"
        certificates = []

        if not live_path.exists():
            return certificates

        for domain_dir in live_path.iterdir():
            if domain_dir.is_dir():
                cert_info = await self.get_certificate_info(domain_dir.name)
                if cert_info:
                    certificates.append(cert_info)

        return certificates

    async def check_certificate_expiry(self, domain: str, days_threshold: int = 30) -> Dict[str, Any]:
        """Check if certificate is expiring soon"""
        cert_info = await self.get_certificate_info(domain)

        if not cert_info:
            return {
                "domain": domain,
                "status": "not_found",
                "message": "Certificate not found",
            }

        days_until_expiry = cert_info.get("days_until_expiry", 0)

        if days_until_expiry <= 0:
            status = "expired"
            message = f"Certificate expired {abs(days_until_expiry)} days ago"
        elif days_until_expiry <= days_threshold:
            status = "expiring_soon"
            message = f"Certificate expires in {days_until_expiry} days"
        else:
            status = "valid"
            message = f"Certificate valid for {days_until_expiry} days"

        return {
            "domain": domain,
            "status": status,
            "message": message,
            "days_until_expiry": days_until_expiry,
            "expires_at": cert_info.get("expires_at"),
        }

    async def auto_renew_certificates(self) -> Dict[str, Any]:
        """Auto-renew certificates that are expiring soon"""
        logger.info("Starting automatic certificate renewal")

        certificates = await self.list_certificates()
        renewal_results = []

        for cert_info in certificates:
            domain = cert_info["domain"]
            days_until_expiry = cert_info.get("days_until_expiry", 0)

            if days_until_expiry <= settings.tls_renewal_days:
                logger.info(f"Renewing certificate for {domain} (expires in {days_until_expiry} days)")
                result = await self.renew_certificate(domain)
                renewal_results.append({
                    "domain": domain,
                    "result": result,
                })
            else:
                logger.debug(f"Certificate for {domain} not due for renewal ({days_until_expiry} days)")

        return {
            "renewed_count": len(renewal_results),
            "renewals": renewal_results,
        }

    async def _build_certbot_command(
        self,
        domain: str,
        challenge_type: str,
        force_renewal: bool,
        wildcard: bool,
    ) -> List[str]:
        """Build certbot command"""
        cmd = ["certbot", "certonly", "--non-interactive", "--agree-tos"]

        # Email
        cmd.extend(["--email", self.email])

        # Staging
        if self.staging:
            cmd.append("--staging")

        # Challenge type
        if challenge_type == "http-01":
            cmd.extend([
                "--webroot",
                "--webroot-path", str(self.certbot_webroot),
            ])
        elif challenge_type == "dns-01":
            # DNS challenge requires DNS provider plugin
            cmd.extend([
                "--manual",
                "--preferred-challenges", "dns",
                "--manual-public-ip-logging-ok",
            ])

        # Domain
        if wildcard:
            cmd.extend(["-d", f"*.{domain}", "-d", domain])
        else:
            cmd.extend(["-d", domain])

        # Force renewal
        if force_renewal:
            cmd.append("--force-renewal")

        return cmd

    async def test_certificate_connection(self, domain: str, port: int = 443) -> Dict[str, Any]:
        """Test SSL connection to domain"""
        try:
            context = ssl.create_default_context()
            with socket.create_connection((domain, port), timeout=10) as sock:
                with context.wrap_socket(sock, server_hostname=domain) as ssock:
                    cert = ssock.getpeercert()
                    return {
                        "success": True,
                        "message": "SSL connection successful",
                        "subject": dict(x[0] for x in cert["subject"]),
                        "issuer": dict(x[0] for x in cert["issuer"]),
                        "version": cert.get("version"),
                        "serial_number": cert.get("serialNumber"),
                        "not_before": cert.get("notBefore"),
                        "not_after": cert.get("notAfter"),
                    }

        except Exception as e:
            logger.error(f"SSL connection test failed for {domain}: {e}")
            return {
                "success": False,
                "message": f"SSL connection failed: {str(e)}",
            }