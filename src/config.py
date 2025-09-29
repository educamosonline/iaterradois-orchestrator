from pathlib import Path
from typing import Dict, List, Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Terra Orchestrator"
    app_version: str = "1.1.0"
    debug: bool = Field(default=False)
    environment: str = Field(default="production")

    # API Configuration
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_prefix: str = Field(default="/v1")
    api_jwt_secret: str = Field(default="change-me-in-production")
    api_jwt_algorithm: str = Field(default="HS256")
    api_jwt_expiry_hours: int = Field(default=24)
    api_allowed_ips: List[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])

    # Database
    database_url: str = Field(default="sqlite+aiosqlite:///./orchestrator.db")
    mongodb_uri: Optional[str] = Field(default=None)

    # Paths
    base_path: Path = Field(default_factory=lambda: Path("/opt/orchestrator"))
    terra_base_path: Path = Field(default_factory=lambda: Path("/opt/terra"))
    nginx_sites_path: Path = Field(default_factory=lambda: Path("/etc/nginx/sites-available"))
    nginx_enabled_path: Path = Field(default_factory=lambda: Path("/etc/nginx/sites-enabled"))
    letsencrypt_path: Path = Field(default_factory=lambda: Path("/etc/letsencrypt"))
    certbot_webroot: Path = Field(default_factory=lambda: Path("/var/www/certbot"))
    templates_path: Path = Field(default_factory=lambda: Path("/opt/orchestrator/templates"))

    # Docker
    docker_socket: str = Field(default="unix:///var/run/docker.sock")
    docker_network: str = Field(default="terra_network")
    docker_registry: str = Field(default="terra")

    # Service Mapping (host -> service)
    service_mapping: Dict[str, Dict] = Field(default_factory=lambda: {
        "iaterradois.com": {
            "service": "frontend",
            "port": 3000,
            "type": "apex"
        },
        "www.iaterradois.com": {
            "service": "redirect",
            "target": "iaterradois.com",
            "type": "redirect"
        },
        "bff.iaterradois.com": {
            "service": "bff",
            "port": 3001,
            "type": "subdomain"
        },
        "agent.iaterradois.com": {
            "service": "agent",
            "port": 3002,
            "type": "subdomain"
        },
        "voice.iaterradois.com": {
            "service": "voice",
            "port": 3003,
            "type": "subdomain"
        },
        "jorgeforbes.iaterradois.com": {
            "service": "frontend",
            "port": 3000,
            "path": "/jorgeforbes",
            "type": "subdomain"
        },
        "avatar.iaterradois.com": {
            "service": "frontend",
            "port": 3000,
            "path": "/avatar",
            "type": "subdomain"
        }
    })

    # TLS/Certbot
    letsencrypt_email: str = Field(default="admin@iaterradois.com")
    letsencrypt_staging: bool = Field(default=False)
    tls_renewal_days: int = Field(default=30)

    # Health Check
    health_check_timeout: int = Field(default=30)
    health_check_interval: int = Field(default=5)
    health_check_max_retries: int = Field(default=6)

    # Job Configuration
    job_timeout_seconds: int = Field(default=300)
    job_cleanup_days: int = Field(default=30)
    max_concurrent_jobs: int = Field(default=5)

    # Observability
    enable_metrics: bool = Field(default=True)
    enable_tracing: bool = Field(default=False)
    log_level: str = Field(default="INFO")
    log_format: str = Field(default="json")

    # Secrets
    portkey_api_key: Optional[str] = Field(default=None)
    portkey_base_url: str = Field(default="https://api.portkey.ai/v1")
    default_jwt_secret_length: int = Field(default=64)

    # Blue-Green Deployment
    blue_green_port_range_start: int = Field(default=4000)
    blue_green_port_range_end: int = Field(default=4999)

    @field_validator("base_path", "terra_base_path", "templates_path", mode="before")
    @classmethod
    def validate_paths(cls, v):
        if isinstance(v, str):
            return Path(v)
        return v

    def get_service_config(self, host: str) -> Optional[Dict]:
        """Get service configuration for a given host"""
        return self.service_mapping.get(host)

    def ensure_directories(self):
        """Ensure all required directories exist"""
        dirs = [
            self.base_path,
            self.terra_base_path,
            self.templates_path,
            self.base_path / "logs",
            self.base_path / "backups",
        ]
        for directory in dirs:
            directory.mkdir(parents=True, exist_ok=True)


settings = Settings()