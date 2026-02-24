from redis.asyncio import Redis

QUEUE_KEY = "fulfillment:queue"
LOCK_KEY_PREFIX = "fulfillment:lock:"
ATTEMPT_KEY_PREFIX = "fulfillment:attempts:"
COMPLETED_KEY_PREFIX = "fulfillment:done:"

async def enqueue_order(redis: Redis, order_id: int):
    await redis.lpush(QUEUE_KEY, order_id)

async def acquire_lock(redis: Redis, order_id: int, ttl: int = 60) -> bool:
    return await redis.set(f"{LOCK_KEY_PREFIX}{order_id}", "1", ex=ttl, nx=True) is True

async def release_lock(redis: Redis, order_id: int):
    await redis.delete(f"{LOCK_KEY_PREFIX}{order_id}")

async def increment_attempt(redis: Redis, order_id: int) -> int:
    return int(await redis.incr(f"{ATTEMPT_KEY_PREFIX}{order_id}"))

async def get_attempts(redis: Redis, order_id: int) -> int:
    v = await redis.get(f"{ATTEMPT_KEY_PREFIX}{order_id}")
    return int(v) if v else 0

async def mark_completed(redis: Redis, order_id: int):
    await redis.set(f"{COMPLETED_KEY_PREFIX}{order_id}", "1")

async def is_completed(redis: Redis, order_id: int) -> bool:
    return await redis.get(f"{COMPLETED_KEY_PREFIX}{order_id}") is not None

async def queue_length(redis: Redis) -> int:
    return await redis.llen(QUEUE_KEY)

async def remove_from_queue(redis: Redis, order_id: int) -> int:
    # Remove all occurrences
    return await redis.lrem(QUEUE_KEY, 0, str(order_id)) + await redis.lrem(QUEUE_KEY, 0, order_id)

async def reset_attempts(redis: Redis, order_id: int):
    await redis.delete(f"{ATTEMPT_KEY_PREFIX}{order_id}")

async def active_locks_count(redis: Redis) -> int:
    count = 0
    async for _ in redis.scan_iter(f"{LOCK_KEY_PREFIX}*"):
        count += 1
    return count
