from typing import Dict, List, Optional, Any
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, ConfigDict
from enum import Enum


class JobStatus(str, Enum):
    """Job status enumeration"""
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(str, Enum):
    """Job type enumeration"""
    PROVISION = "provision"
    DEPLOY = "deploy"
    ENABLE = "enable"
    DISABLE = "disable"
    ROLLBACK = "rollback"
    ROTATE_SECRETS = "rotate_secrets"
    DEPROVISION = "deprovision"


class ServiceType(str, Enum):
    """Service type enumeration"""
    BFF = "bff"
    AGENT = "agent"
    VOICE = "voice"
    FRONTEND = "frontend"


class TLSChallenge(str, Enum):
    """TLS challenge type"""
    HTTP_01 = "http-01"
    DNS_01 = "dns-01"


# Request Schemas

class TLSConfig(BaseModel):
    """TLS configuration"""
    mode: str = Field(default="auto", description="TLS mode: auto, manual, or disabled")
    challenge: TLSChallenge = Field(default=TLSChallenge.HTTP_01)
    wildcard: bool = Field(default=False)
    email: Optional[str] = Field(default=None, description="Override Let's Encrypt email")


class DatabaseConfig(BaseModel):
    """Database configuration"""
    needs_mongo: bool = Field(default=False)
    database: str = Field(default="terra")
    apply_indexes: bool = Field(default=True)
    ttl_days: Optional[int] = Field(default=30)


class ObservabilityConfig(BaseModel):
    """Observability configuration"""
    portkey: bool = Field(default=True)
    extra_headers: Dict[str, str] = Field(default_factory=dict)
    enable_metrics: bool = Field(default=True)
    enable_tracing: bool = Field(default=False)


class ProvisionRequest(BaseModel):
    """Provision request schema"""
    host: str = Field(..., description="Host/subdomain to provision")
    service: ServiceType = Field(..., description="Service type to deploy")
    version: str = Field(default="latest", description="Service version")
    ports: Optional[Dict[str, int]] = Field(default=None, description="Port configuration")
    env_overrides: Optional[Dict[str, Any]] = Field(default_factory=dict)
    tls: Optional[TLSConfig] = Field(default_factory=TLSConfig)
    db: Optional[DatabaseConfig] = Field(default_factory=DatabaseConfig)
    observability: Optional[ObservabilityConfig] = Field(default_factory=ObservabilityConfig)
    zero_downtime: bool = Field(default=True)
    dry_run: bool = Field(default=False)
    force: bool = Field(default=False, description="Force provision even if DNS not ready")

    @field_validator("host")
    @classmethod
    def validate_host(cls, v: str) -> str:
        if not v or len(v) > 255:
            raise ValueError("Invalid host")
        return v.lower()


class DeployRequest(BaseModel):
    """Deploy request schema"""
    host: str = Field(..., description="Host to deploy to")
    version: str = Field(..., description="New version to deploy")
    zero_downtime: bool = Field(default=True)
    health_check_timeout: int = Field(default=60)
    rollback_on_failure: bool = Field(default=True)
    dry_run: bool = Field(default=False)


class EnableDisableRequest(BaseModel):
    """Enable/Disable request schema"""
    host: str = Field(..., description="Host to enable/disable")
    reason: Optional[str] = Field(default=None, description="Reason for operation")


class RollbackRequest(BaseModel):
    """Rollback request schema"""
    host: str = Field(..., description="Host to rollback")
    target_version: Optional[str] = Field(default=None, description="Specific version to rollback to")
    force: bool = Field(default=False)


class RotateSecretsRequest(BaseModel):
    """Rotate secrets request schema"""
    host: str = Field(..., description="Host to rotate secrets for")
    secrets: Optional[List[str]] = Field(default=None, description="Specific secrets to rotate")
    restart_service: bool = Field(default=True)


class DeprovisionRequest(BaseModel):
    """Deprovision request schema"""
    host: str = Field(..., description="Host to deprovision")
    purge: bool = Field(default=False, description="Remove all data including volumes")
    backup: bool = Field(default=True, description="Create backup before deprovisioning")
    force: bool = Field(default=False)


# Response Schemas

class JobResponse(BaseModel):
    """Job response schema"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: JobType
    status: JobStatus
    host: str
    service: Optional[str] = None
    version: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_by: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    artifacts: Optional[Dict[str, Any]] = None


class JobListResponse(BaseModel):
    """Job list response"""
    jobs: List[JobResponse]
    total: int
    page: int
    per_page: int


class ServiceStateResponse(BaseModel):
    """Service state response"""
    model_config = ConfigDict(from_attributes=True)

    host: str
    service: str
    enabled: bool
    version: Optional[str] = None
    container_id: Optional[str] = None
    container_name: Optional[str] = None
    port: Optional[int] = None
    health_status: Optional[str] = None
    tls_enabled: bool
    tls_expiry: Optional[datetime] = None
    provisioned_at: datetime
    last_deployed_at: Optional[datetime] = None
    last_health_check: Optional[datetime] = None


class HealthResponse(BaseModel):
    """Health check response"""
    status: str
    version: str
    environment: str
    timestamp: datetime
    checks: Dict[str, bool]
    jobs: Dict[str, int]


class ProvisionResponse(BaseModel):
    """Provision response"""
    job_id: str
    status: str
    message: str
    host: str
    service: str
    artifacts: Optional[Dict[str, Any]] = None


class DeployResponse(BaseModel):
    """Deploy response"""
    job_id: str
    status: str
    message: str
    host: str
    old_version: Optional[str] = None
    new_version: str
    rollback_available: bool = False


class OperationResponse(BaseModel):
    """Generic operation response"""
    job_id: str
    status: str
    message: str
    operation: str
    host: str
    details: Optional[Dict[str, Any]] = None