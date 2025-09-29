from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import declarative_base
from sqlalchemy import Column, String, DateTime, JSON, Enum, Integer, Boolean, Text
from datetime import datetime
import enum
import uuid

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)

# Create async engine
engine = create_async_engine(
    settings.database_url,
    echo=settings.debug,
    future=True,
)

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

# Base class for models
Base = declarative_base()


class JobStatus(enum.Enum):
    """Job status enumeration"""
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobType(enum.Enum):
    """Job type enumeration"""
    PROVISION = "provision"
    DEPLOY = "deploy"
    ENABLE = "enable"
    DISABLE = "disable"
    ROLLBACK = "rollback"
    ROTATE_SECRETS = "rotate_secrets"
    DEPROVISION = "deprovision"


class Job(Base):
    """Job model for tracking orchestration operations"""
    __tablename__ = "jobs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    type = Column(Enum(JobType), nullable=False)
    status = Column(Enum(JobStatus), nullable=False, default=JobStatus.PENDING)

    # Request data
    host = Column(String(255), nullable=False, index=True)
    service = Column(String(100), nullable=True)
    version = Column(String(50), nullable=True)
    params = Column(JSON, nullable=True)

    # Metadata
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_by = Column(String(100), nullable=True)

    # Results
    result = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)
    logs = Column(Text, nullable=True)

    # Artifacts
    artifacts = Column(JSON, nullable=True)  # paths, container_ids, etc.


class ServiceState(Base):
    """Service state tracking"""
    __tablename__ = "service_states"

    id = Column(Integer, primary_key=True)
    host = Column(String(255), nullable=False, unique=True, index=True)
    service = Column(String(100), nullable=False)

    # Current state
    enabled = Column(Boolean, nullable=False, default=True)
    version = Column(String(50), nullable=True)
    container_id = Column(String(100), nullable=True)
    container_name = Column(String(100), nullable=True)

    # Configuration
    port = Column(Integer, nullable=True)
    env_hash = Column(String(64), nullable=True)  # Hash of env vars for change detection
    config = Column(JSON, nullable=True)

    # Timestamps
    provisioned_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    last_deployed_at = Column(DateTime, nullable=True)
    last_health_check = Column(DateTime, nullable=True)
    health_status = Column(String(20), nullable=True)

    # TLS
    tls_enabled = Column(Boolean, nullable=False, default=True)
    tls_expiry = Column(DateTime, nullable=True)

    # Rollback info
    previous_version = Column(String(50), nullable=True)
    previous_container_id = Column(String(100), nullable=True)


class AuditLog(Base):
    """Audit log for all operations"""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    timestamp = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)

    # Operation details
    operation = Column(String(50), nullable=False)
    job_id = Column(String(36), nullable=True, index=True)

    # Who/What
    user = Column(String(100), nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(255), nullable=True)

    # Target
    host = Column(String(255), nullable=True)
    service = Column(String(100), nullable=True)

    # Details
    params = Column(JSON, nullable=True)
    result = Column(String(20), nullable=True)
    error = Column(Text, nullable=True)


async def init_db():
    """Initialize database tables"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database initialized")


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Get database session"""
    async with AsyncSessionLocal() as session:
        yield session