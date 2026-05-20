"""
Redis-backed job queue abstraction.

The scheduler consumes from the same key via RPOP / BRPOP.
Queue key: ``jobs:queue``
"""
import logging

import redis.asyncio as aioredis

log = logging.getLogger(__name__)

QUEUE_KEY = "jobs:queue"


class JobQueue:
    """Thin wrapper around a Redis list used as a FIFO work queue."""

    def __init__(self, redis: aioredis.Redis) -> None:
        self._redis = redis

    async def enqueue(self, job_id: str) -> None:
        """Push a job ID to the left of the queue (scheduler pops from the right)."""
        await self._redis.lpush(QUEUE_KEY, job_id)
        log.info("Job enqueued", extra={"job_id": job_id, "queue": QUEUE_KEY})

    async def depth(self) -> int:
        """Return the current number of items waiting in the queue."""
        return int(await self._redis.llen(QUEUE_KEY))
