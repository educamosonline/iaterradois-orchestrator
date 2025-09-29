import logging
import sys
from typing import Any, Dict

import structlog
from structlog.processors import CallsiteParameter, CallsiteParameterAdder

from src.config import settings


def setup_logging():
    """Configure structured logging for the application"""

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            CallsiteParameterAdder(
                parameters=[
                    CallsiteParameter.FILENAME,
                    CallsiteParameter.FUNC_NAME,
                    CallsiteParameter.LINENO,
                ]
            ),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.dict_tracebacks,
            structlog.processors.EventRenamer("message"),
            structlog.processors.JSONRenderer() if settings.log_format == "json"
            else structlog.dev.ConsoleRenderer(),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Configure standard logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, settings.log_level.upper()),
    )

    # Suppress noisy loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("docker").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str = __name__) -> structlog.stdlib.BoundLogger:
    """Get a configured logger instance"""
    return structlog.get_logger(name)


def log_event(
    logger: structlog.stdlib.BoundLogger,
    event: str,
    level: str = "info",
    **kwargs: Any
) -> None:
    """Log an event with structured data"""
    log_method = getattr(logger, level.lower())
    log_method(event, **kwargs)


class AuditLogger:
    """Audit logger for tracking operations"""

    def __init__(self):
        self.logger = get_logger("audit")

    def log_operation(
        self,
        operation: str,
        user: str,
        params: Dict[str, Any],
        result: str,
        job_id: str = None,
        **extra: Any
    ) -> None:
        """Log an auditable operation"""
        self.logger.info(
            "audit_log",
            operation=operation,
            user=user,
            params=params,
            result=result,
            job_id=job_id,
            **extra
        )

    def log_provision(self, host: str, service: str, user: str, **kwargs):
        """Log provisioning operation"""
        self.log_operation(
            operation="provision",
            user=user,
            params={"host": host, "service": service},
            result="initiated",
            **kwargs
        )

    def log_deploy(self, host: str, version: str, user: str, **kwargs):
        """Log deployment operation"""
        self.log_operation(
            operation="deploy",
            user=user,
            params={"host": host, "version": version},
            result="initiated",
            **kwargs
        )

    def log_deprovision(self, host: str, user: str, purge: bool = False, **kwargs):
        """Log deprovisioning operation"""
        self.log_operation(
            operation="deprovision",
            user=user,
            params={"host": host, "purge": purge},
            result="initiated",
            **kwargs
        )


audit_logger = AuditLogger()