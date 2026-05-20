"""
Redis client singleton and FastAPI dependency.

Override ``get_redis`` in tests via ``app.dependency_overrides``.
"""
import redis.asyncio as aioredis

from app.config import settings

_redis: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    """FastAPI dependency: returns a shared Redis client."""
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis
