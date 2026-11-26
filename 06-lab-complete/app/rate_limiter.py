"""
Rate limiting (tiêu chí 7) — sliding window log trong Redis.

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây
  • Vượt giới hạn → HTTP 429 + header Retry-After
  • State nằm trong Redis (sorted set, score = thời điểm request) → mọi worker / instance
    dùng chung và vẫn còn sau khi restart agent

Toàn bộ "dọn timestamp cũ → đếm → thêm request" chạy trong 1 Lua script nên atomic:
2 worker nhận request cùng lúc không thể cùng lọt qua khi chỉ còn 1 slot.
"""
import logging
import math
import time
import uuid

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60

# KEYS[1] = zset; ARGV = now_ms, window_ms, limit, member
# Trả về {1, remaining, 0} nếu cho qua; {0, 0, retry_after_ms} nếu bị chặn
_SLIDING_WINDOW = r.register_script("""
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - window)
local count = redis.call('ZCARD', KEYS[1])
if count >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then retry = tonumber(oldest[2]) + window - now end
  return {0, 0, retry}
end
redis.call('ZADD', KEYS[1], now, ARGV[4])
redis.call('PEXPIRE', KEYS[1], window)
return {1, limit - count - 1, 0}
""")


def check_rate_limit(key: str) -> dict:
    """key = key_id của API key. Vượt giới hạn → 429; Redis lỗi → 503 (fail closed)."""
    limit = settings.rate_limit_per_minute
    now_ms = int(time.time() * 1000)
    try:
        allowed, remaining, retry_ms = _SLIDING_WINDOW(
            keys=[f"ratelimit:{key}"],
            args=[now_ms, WINDOW_SECONDS * 1000, limit, f"{now_ms}-{uuid.uuid4().hex[:8]}"],
        )
    except redis.RedisError as exc:
        logger.error("rate_limit_backend_down", extra={"error": type(exc).__name__})
        raise HTTPException(status_code=503, detail="Rate limiter unavailable, try again later")

    if not allowed:
        retry_after = max(1, math.ceil(int(retry_ms) / 1000))
        logger.warning("rate_limited", extra={"key_id": key, "limit": limit, "retry_after_s": retry_after})
        raise HTTPException(
            status_code=429,
            detail={"error": "Rate limit exceeded", "limit": limit,
                    "window_seconds": WINDOW_SECONDS, "retry_after_seconds": retry_after},
            headers={"Retry-After": str(retry_after), "X-RateLimit-Limit": str(limit),
                     "X-RateLimit-Remaining": "0"},
        )
    return {"limit": limit, "remaining": int(remaining)}
