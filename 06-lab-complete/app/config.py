"""
Config — 12-Factor: mọi cấu hình đọc từ biến môi trường (tiêu chí 9).

Thứ tự ưu tiên: biến môi trường thật > file .env (nếu có, chỉ để chạy local) > giá trị mặc định.
Không có secret nào nằm trong code: AGENT_API_KEY mặc định là chuỗi rỗng.
"""
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

# override=False: env do platform / docker / script chấm đặt luôn thắng file .env
load_dotenv(override=False)


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else default


def _optional_float(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    return float(raw) if raw else None


@dataclass(frozen=True)
class Settings:
    port: int = field(default_factory=lambda: _int("PORT", 8000))
    environment: str = field(default_factory=lambda: os.getenv("ENVIRONMENT", "development").strip().lower())
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").strip().upper())
    agent_api_key: str = field(default_factory=lambda: os.getenv("AGENT_API_KEY", "").strip())
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0").strip())
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 10))
    daily_budget_usd: float = field(default_factory=lambda: _float("DAILY_BUDGET_USD", 1.0))
    # Tuỳ chọn: đặt thì cost guard chặn thêm theo tháng
    monthly_budget_usd: float | None = field(default_factory=lambda: _optional_float("MONTHLY_BUDGET_USD"))

    def validate(self) -> None:
        """Fail fast: thà không khởi động còn hơn chạy staging/production mà không có auth."""
        errors = []
        if self.environment != "development" and not self.agent_api_key:
            errors.append(f"AGENT_API_KEY must be set when ENVIRONMENT={self.environment}")
        if self.rate_limit_per_minute < 1:
            errors.append("RATE_LIMIT_PER_MINUTE must be >= 1")
        if self.daily_budget_usd <= 0:
            errors.append("DAILY_BUDGET_USD must be > 0")
        if self.monthly_budget_usd is not None and self.monthly_budget_usd <= 0:
            errors.append("MONTHLY_BUDGET_USD must be > 0")
        if errors:
            raise RuntimeError("; ".join(errors))


settings = Settings()
