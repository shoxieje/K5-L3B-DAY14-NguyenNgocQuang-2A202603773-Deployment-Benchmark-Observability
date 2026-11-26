"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

  • Đọc REDIS_URL từ config
  • redis.from_url() KHÔNG mở kết nối ngay → app khởi động được khi Redis chưa sẵn sàng
  • Timeout ngắn: Redis chết thì request lỗi nhanh, /ready trả 503 nhanh, không treo worker
"""
import logging

import redis

from app.config import settings

logger = logging.getLogger(__name__)

r: redis.Redis = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=1.0,
    socket_timeout=1.0,
    health_check_interval=30,
)


def redis_healthy() -> bool:
    """Dùng cho GET /ready: ping được Redis → True, mọi lỗi kết nối → False."""
    try:
        return bool(r.ping())
    except redis.RedisError as exc:
        logger.warning("redis_unhealthy", extra={"error": type(exc).__name__})
        return False


def close() -> None:
    try:
        r.close()
    except redis.RedisError:
        pass
