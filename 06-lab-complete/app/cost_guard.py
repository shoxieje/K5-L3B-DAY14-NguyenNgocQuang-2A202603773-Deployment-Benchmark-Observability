"""
Cost guard (tiêu chí 8).

  • Cộng dồn chi phí LLM (tính theo token) vào Redis — chung cho mọi worker / instance
  • Tổng chi phí trong ngày (UTC) ≥ DAILY_BUDGET_USD, hoặc trong tháng ≥ MONTHLY_BUDGET_USD
    (nếu có đặt) → HTTP 402
  • Tiền lưu dạng số nguyên micro-USD (INCRBY) → không có lỗi làm tròn float
  • Key theo ngày / tháng → tự reset khi sang ngày / tháng mới, TTL để Redis tự dọn
"""
import logging
from datetime import datetime, timezone

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

logger = logging.getLogger(__name__)

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

MICRO = 1_000_000
WARN_AT = 0.8


def _keys(now: datetime) -> tuple[str, str]:
    return f"cost:day:{now:%Y-%m-%d}", f"cost:month:{now:%Y-%m}"


def _budgets() -> list[tuple[str, int, int]]:
    """[(tên, budget micro-USD, vị trí key)]"""
    out = [("daily", int(round(settings.daily_budget_usd * MICRO)), 0)]
    if settings.monthly_budget_usd is not None:
        out.append(("monthly", int(round(settings.monthly_budget_usd * MICRO)), 1))
    return out


def estimate_tokens(text: str) -> int:
    """Ước lượng thô ~ 4 ký tự / token (mock LLM không trả usage thật)."""
    return max(1, len(text) // 4)


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → 402; Redis lỗi → 503 (fail closed, không tiêu tiền mù)."""
    keys = _keys(datetime.now(timezone.utc))
    try:
        spent = [int(v or 0) for v in r.mget(keys)]
    except redis.RedisError as exc:
        logger.error("cost_backend_down", extra={"error": type(exc).__name__})
        raise HTTPException(status_code=503, detail="Cost guard unavailable, try again later")

    for name, budget, idx in _budgets():
        if spent[idx] >= budget:
            logger.warning("budget_exceeded", extra={"period": name, "spent_usd": spent[idx] / MICRO,
                                                    "budget_usd": budget / MICRO})
            raise HTTPException(
                status_code=402,
                detail={"error": f"{name.capitalize()} budget exceeded",
                        "spent_usd": spent[idx] / MICRO, "budget_usd": budget / MICRO},
            )
        if spent[idx] >= budget * WARN_AT:
            logger.warning("budget_warning", extra={"period": name, "used_pct": round(spent[idx] / budget * 100, 1)})


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí request vào tổng ngày + tháng, trả về chi phí request (USD)."""
    cost_usd = input_tokens / 1000 * PRICE_INPUT_PER_1K + output_tokens / 1000 * PRICE_OUTPUT_PER_1K
    cost_micro = max(1, int(round(cost_usd * MICRO)))   # mỗi request tốn ít nhất 1 micro-USD
    day_key, month_key = _keys(datetime.now(timezone.utc))
    try:
        pipe = r.pipeline(transaction=True)
        pipe.incrby(day_key, cost_micro)
        pipe.expire(day_key, 2 * 24 * 3600)
        pipe.incrby(month_key, cost_micro)
        pipe.expire(month_key, 40 * 24 * 3600)
        pipe.execute()
    except redis.RedisError as exc:
        # LLM đã được gọi rồi — không trả lỗi cho user, nhưng log để còn đối soát
        logger.error("cost_record_failed", extra={"error": type(exc).__name__, "cost_usd": cost_micro / MICRO})
    return cost_micro / MICRO
