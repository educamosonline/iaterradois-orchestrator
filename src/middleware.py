import time
import uuid
from typing import Callable
from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
import jwt

from src.config import settings
from src.logging_config import get_logger

logger = get_logger(__name__)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Add unique request ID to each request"""

    async def dispatch(self, request: Request, call_next: Callable):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id

        start_time = time.time()

        response = await call_next(request)

        process_time = time.time() - start_time

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time"] = str(process_time)

        logger.info(
            "request_completed",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            process_time=process_time,
        )

        return response


class SecurityMiddleware(BaseHTTPMiddleware):
    """Security middleware for IP allowlist and JWT validation"""

    EXEMPT_PATHS = ["/", f"{settings.api_prefix}/health", f"{settings.api_prefix}/docs",
                    f"{settings.api_prefix}/redoc", f"{settings.api_prefix}/openapi.json"]

    async def dispatch(self, request: Request, call_next: Callable):
        # Check if path is exempt
        if request.url.path in self.EXEMPT_PATHS:
            return await call_next(request)

        # In debug mode, skip security checks
        if settings.debug:
            request.state.user = "debug_user"
            return await call_next(request)

        # Check IP allowlist
        client_ip = request.client.host
        if client_ip not in settings.api_allowed_ips:
            logger.warning(
                "IP not allowed",
                ip=client_ip,
                path=request.url.path,
            )
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"error": "Access denied"},
            )

        # Check JWT token
        auth_header = request.headers.get("Authorization")
        if not auth_header or not auth_header.startswith("Bearer "):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "Missing or invalid authorization header"},
            )

        token = auth_header.split(" ")[1]
        try:
            payload = jwt.decode(
                token,
                settings.api_jwt_secret,
                algorithms=[settings.api_jwt_algorithm],
            )
            request.state.user = payload.get("sub", "unknown")
        except jwt.ExpiredSignatureError:
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "Token expired"},
            )
        except jwt.InvalidTokenError as e:
            logger.warning("Invalid token", error=str(e))
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "Invalid token"},
            )

        response = await call_next(request)

        # Add security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        return response