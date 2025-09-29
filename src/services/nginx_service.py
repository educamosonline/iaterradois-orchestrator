import asyncio
import os
from pathlib import Path
from typing import Dict, Optional, List
from jinja2 import Template, Environment, FileSystemLoader

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class NginxService:
    """Service for managing Nginx configuration"""

    def __init__(self):
        self.sites_available = settings.nginx_sites_path
        self.sites_enabled = settings.nginx_enabled_path
        self.templates_path = settings.templates_path / "nginx"

        # Create Jinja2 environment
        if self.templates_path.exists():
            self.jinja_env = Environment(
                loader=FileSystemLoader(str(self.templates_path)),
                autoescape=False,
            )
        else:
            self.jinja_env = None

    async def create_vhost(
        self,
        host: str,
        service: str,
        port: int,
        tls_enabled: bool = True,
        extra_headers: Optional[Dict[str, str]] = None,
        path_prefix: Optional[str] = None,
    ) -> str:
        """
        Create Nginx vhost configuration

        Args:
            host: The hostname
            service: Service name
            port: Internal port to proxy to
            tls_enabled: Whether TLS is enabled
            extra_headers: Additional headers to add
            path_prefix: Path prefix for routing

        Returns:
            Path to the created configuration file
        """
        config_file = self.sites_available / f"{host}.conf"

        # Generate configuration
        config = await self._generate_vhost_config(
            host=host,
            service=service,
            port=port,
            tls_enabled=tls_enabled,
            extra_headers=extra_headers,
            path_prefix=path_prefix,
        )

        # Write configuration
        config_file.write_text(config)
        logger.info(f"Created Nginx vhost config: {config_file}")

        return str(config_file)

    async def create_redirect(self, source_host: str, target_host: str) -> str:
        """
        Create redirect vhost configuration

        Args:
            source_host: Source hostname
            target_host: Target hostname

        Returns:
            Path to the created configuration file
        """
        config_file = self.sites_available / f"{source_host}.conf"

        config = f"""# Redirect configuration for {source_host}
server {{
    listen 80;
    listen [::]:80;
    server_name {source_host};

    location /.well-known/acme-challenge/ {{
        root /var/www/certbot;
    }}

    location / {{
        return 301 https://{target_host}$request_uri;
    }}
}}

server {{
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name {source_host};

    ssl_certificate /etc/letsencrypt/live/{source_host}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{source_host}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;

    return 301 https://{target_host}$request_uri;
}}
"""

        config_file.write_text(config)
        logger.info(f"Created redirect config: {source_host} -> {target_host}")

        return str(config_file)

    async def enable_site(self, host: str) -> bool:
        """Enable a site by creating symlink"""
        source = self.sites_available / f"{host}.conf"
        target = self.sites_enabled / f"{host}.conf"

        if not source.exists():
            logger.error(f"Site config not found: {source}")
            return False

        if target.exists():
            logger.warning(f"Site already enabled: {host}")
            return True

        try:
            target.symlink_to(source)
            logger.info(f"Enabled site: {host}")
            return True
        except Exception as e:
            logger.error(f"Failed to enable site {host}: {e}")
            return False

    async def disable_site(self, host: str) -> bool:
        """Disable a site by removing symlink"""
        target = self.sites_enabled / f"{host}.conf"

        if not target.exists():
            logger.warning(f"Site not enabled: {host}")
            return True

        try:
            target.unlink()
            logger.info(f"Disabled site: {host}")
            return True
        except Exception as e:
            logger.error(f"Failed to disable site {host}: {e}")
            return False

    async def remove_site(self, host: str) -> bool:
        """Remove site configuration completely"""
        await self.disable_site(host)

        config_file = self.sites_available / f"{host}.conf"
        if config_file.exists():
            try:
                config_file.unlink()
                logger.info(f"Removed site config: {host}")
                return True
            except Exception as e:
                logger.error(f"Failed to remove site config {host}: {e}")
                return False

        return True

    async def test_config(self) -> bool:
        """Test Nginx configuration"""
        try:
            result = await asyncio.create_subprocess_exec(
                "nginx", "-t",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await result.communicate()

            if result.returncode == 0:
                logger.info("Nginx configuration test passed")
                return True
            else:
                logger.error(f"Nginx configuration test failed: {stderr.decode()}")
                return False

        except Exception as e:
            logger.error(f"Failed to test Nginx config: {e}")
            return False

    async def reload(self) -> bool:
        """Reload Nginx configuration"""
        if not await self.test_config():
            logger.error("Configuration test failed, skipping reload")
            return False

        try:
            result = await asyncio.create_subprocess_exec(
                "systemctl", "reload", "nginx",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await result.communicate()

            if result.returncode == 0:
                logger.info("Nginx reloaded successfully")
                return True
            else:
                logger.error(f"Failed to reload Nginx: {stderr.decode()}")
                return False

        except Exception as e:
            logger.error(f"Failed to reload Nginx: {e}")
            return False

    async def is_running(self) -> bool:
        """Check if Nginx is running"""
        try:
            result = await asyncio.create_subprocess_exec(
                "systemctl", "is-active", "nginx",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await result.communicate()

            return stdout.decode().strip() == "active"

        except Exception as e:
            logger.error(f"Failed to check Nginx status: {e}")
            return False

    async def _generate_vhost_config(
        self,
        host: str,
        service: str,
        port: int,
        tls_enabled: bool,
        extra_headers: Optional[Dict[str, str]] = None,
        path_prefix: Optional[str] = None,
    ) -> str:
        """Generate Nginx vhost configuration"""

        # Try to use template if available
        if self.jinja_env and (self.templates_path / "vhost.j2").exists():
            template = self.jinja_env.get_template("vhost.j2")
            return template.render(
                host=host,
                service=service,
                port=port,
                tls_enabled=tls_enabled,
                extra_headers=extra_headers or {},
                path_prefix=path_prefix or "/",
            )

        # Fallback to hardcoded template
        headers = ""
        if extra_headers:
            for key, value in extra_headers.items():
                headers += f"    add_header {key} {value} always;\n"

        proxy_pass = f"http://127.0.0.1:{port}"
        if path_prefix and path_prefix != "/":
            proxy_pass += path_prefix

        config = f"""# Configuration for {host}
# Service: {service}

server {{
    listen 80;
    listen [::]:80;
    server_name {host};

    # Let's Encrypt challenge
    location /.well-known/acme-challenge/ {{
        root /var/www/certbot;
    }}

    # Redirect to HTTPS
    location / {{
        return 301 https://$host$request_uri;
    }}
}}
"""

        if tls_enabled:
            config += f"""
server {{
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name {host};

    # SSL certificates
    ssl_certificate /etc/letsencrypt/live/{host}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{host}/privkey.pem;

    # SSL configuration
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;

    # Security headers
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header X-XSS-Protection "1; mode=block" always;

    # Service headers
    add_header X-Host {host} always;
    add_header X-Service {service} always;

{headers}

    # Logging
    access_log /var/log/nginx/{host}_access.log combined;
    error_log /var/log/nginx/{host}_error.log warn;

    # Proxy configuration
    location / {{
        proxy_pass {proxy_pass};
        proxy_http_version 1.1;

        # Headers
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Request-ID $request_id;

        # WebSocket support
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";

        # Timeouts
        proxy_connect_timeout 60s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;

        # Buffering
        proxy_buffering off;
    }}

    # Health check endpoint
    location /readyz {{
        proxy_pass {proxy_pass}/readyz;
        proxy_set_header Host $host;
        access_log off;
    }}
}}
"""

        return config