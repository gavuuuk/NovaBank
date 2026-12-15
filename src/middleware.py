import logging
import time
from collections import defaultdict, deque

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from redis import RedisError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from src.redis_client import redis_client
from src.stats.service import record_request

MAINTENANCE_KEY = "maintenance"
BLOCKED_IPS_KEY = "blocked_ips"

DOCS_PATHS = {"/docs", "/redoc", "/openapi.json"}
MAINTENANCE_ALLOWED_PATHS = DOCS_PATHS | {"/echo"}

access_logger = logging.getLogger("novabank.access")
access_logger.setLevel(logging.INFO)
if not access_logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    access_logger.addHandler(handler)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


class SlidingWindowLimiter:
    def __init__(self, limit: int, window: float):
        self.limit = limit
        self.window = window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = self.hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True


rate_limiter = SlidingWindowLimiter(limit=2, window=1.0)


class TimingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        return response


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            access_logger.info(
                "%s %s -> %s %.1fms ip=%s",
                request.method,
                request.url.path,
                status_code,
                elapsed_ms,
                client_ip(request),
            )


class StatsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in DOCS_PATHS:
            return await call_next(request)

        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000
            route = request.scope.get("route")
            path = getattr(route, "path", None) or "unrouted"
            await record_request(f"{request.method} {path}", status_code, elapsed_ms)


class BlockedIPMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        try:
            blocked = await redis_client.sismember(BLOCKED_IPS_KEY, client_ip(request))
        except RedisError:
            blocked = False
        if blocked:
            return JSONResponse(
                {"detail": "Your IP address is blocked"}, status_code=403
            )
        return await call_next(request)


class MaintenanceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path not in MAINTENANCE_ALLOWED_PATHS:
            try:
                enabled = await redis_client.exists(MAINTENANCE_KEY)
            except RedisError:
                enabled = 0
            if enabled:
                return JSONResponse(
                    {"detail": "Technical maintenance, please try again later"},
                    status_code=503,
                    headers={"Retry-After": "60"},
                )
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in DOCS_PATHS or rate_limiter.allow(client_ip(request)):
            return await call_next(request)
        return JSONResponse(
            {"detail": f"Too many requests, limit is {rate_limiter.limit} per second"},
            status_code=429,
            headers={"Retry-After": "1"},
        )


def setup_middleware(app: FastAPI) -> None:
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(MaintenanceMiddleware)
    app.add_middleware(BlockedIPMiddleware)
    app.add_middleware(StatsMiddleware)
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(TimingMiddleware)
