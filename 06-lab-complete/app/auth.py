"""
API Key authentication (tiêu chí 6).

  • Client gửi header  X-API-Key: <key>
  • Key phải trùng biến môi trường AGENT_API_KEY
  • Thiếu hoặc sai key → HTTP 401
"""
import hashlib
import logging
import secrets

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

logger = logging.getLogger(__name__)

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def key_id(api_key: str) -> str:
    """ID ngắn, không đảo ngược được, của API key — dùng làm khoá Redis và trong log thay vì key thật."""
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]


def verify_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """Dependency cho /ask. Trả về key_id của key hợp lệ."""
    expected = settings.agent_api_key
    # compare_digest: thời gian so sánh không phụ thuộc số ký tự đúng (chống timing attack)
    if not api_key or not expected or not secrets.compare_digest(api_key.encode(), expected.encode()):
        logger.info("auth_failed", extra={"reason": "missing" if not api_key else "invalid"})
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key. Include header: X-API-Key: <key>",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return key_id(api_key)
