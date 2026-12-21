"""Atomic, shared sliding-window limits for public write endpoints."""

import hashlib
import logging
from dataclasses import dataclass
from functools import lru_cache
from uuid import uuid4

from fastapi import HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
if now == 0 then
    local clock = redis.call("TIME")
    now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
end
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call("ZREMRANGEBYSCORE", key, "-inf", now - window)
local count = redis.call("ZCARD", key)
if count >= limit then
    local oldest = redis.call("ZRANGE", key, 0, 0, "WITHSCORES")
    local retry_ms = tonumber(oldest[2]) + window - now
    redis.call("PEXPIRE", key, window)
    return {0, count, redis.call("PTTL", key), math.max(1, math.ceil(retry_ms / 1000))}
end
redis.call("ZADD", key, now, member)
redis.call("PEXPIRE", key, window)
return {1, redis.call("ZCARD", key), redis.call("PTTL", key), 0}
"""


@dataclass(frozen=True)
class RateLimitResult:
    """Decision for one request."""

    allowed: bool
    retry_after_seconds: int


class RedisSlidingWindowRateLimiter:
    """Use one atomic Redis script to enforce a rolling window across API processes."""

    def __init__(
        self, client: Redis, *, name: str, max_requests: int, window_seconds: int
    ) -> None:
        self.client = client
        self.name = name
        self.max_requests = max_requests
        self.window_seconds = window_seconds

    def check(self, client_identifier: str, *, now_ms: int | None = None) -> RateLimitResult:
        """Record one request if allowed, otherwise return the number of seconds to wait."""
        if self.max_requests <= 0:
            return RateLimitResult(allowed=True, retry_after_seconds=0)
        digest = hashlib.sha256(client_identifier.encode()).hexdigest()
        key = f"rainburst:rate-limit:{self.name}:{digest}"
        result: object = self.client.eval(
            _SLIDING_WINDOW_SCRIPT,
            1,
            key,
            str(0 if now_ms is None else now_ms),
            str(self.window_seconds * 1000),
            str(self.max_requests),
            uuid4().hex,
        )
        if not isinstance(result, (list, tuple)) or len(result) != 4:
            raise RedisError("invalid rate-limit response")
        try:
            allowed, _count, ttl_ms, retry_after = map(int, result)
        except (IndexError, TypeError, ValueError) as error:
            raise RedisError("invalid rate-limit response") from error
        if ttl_ms <= 0:
            raise RedisError("rate-limit key has no expiry")
        return RateLimitResult(
            allowed=allowed == 1,
            retry_after_seconds=max(0, retry_after),
        )


@lru_cache(maxsize=4)
def _redis_client(url: str) -> Redis:
    return Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
        health_check_interval=30,
    )


def get_redis_client() -> Redis:
    """Return the process-wide Redis client for the configured shared limiter."""
    url = get_settings().rate_limit_redis_url.get_secret_value()
    return _redis_client(url)


def client_key(request: Request) -> str:
    """Return the client identifier used to isolate rate-limit windows."""
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_rate_limit(
    name: str, request: Request, *, max_requests: int, window_seconds: int
) -> None:
    """Raise 429 for a limit or fail closed with 503 if Redis is unavailable."""
    if max_requests <= 0:
        return
    try:
        limiter = RedisSlidingWindowRateLimiter(
            get_redis_client(),
            name=name,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
        result = limiter.check(client_key(request))
    except (RedisError, OSError, ValueError) as error:
        logger.error(
            "shared rate limiter unavailable",
            extra={"event": "rate_limit_store_unavailable", "limiter": name},
        )
        raise HTTPException(
            status_code=503,
            detail="Rate limiting is temporarily unavailable",
            headers={"Retry-After": "1"},
        ) from error
    if not result.allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests; please try again later",
            headers={"Retry-After": str(result.retry_after_seconds)},
        )
