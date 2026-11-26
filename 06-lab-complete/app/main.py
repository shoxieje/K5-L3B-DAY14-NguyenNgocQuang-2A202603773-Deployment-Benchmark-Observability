"""
Production AI Agent — Part 6 Final Project.

Chạy:   uvicorn app.main:app --workers 2
Chấm:   python check_production_ready.py

Luồng của POST /ask:
    X-API-Key (401) → rate limit theo key, Redis (429) → cost guard, Redis (402) → LLM → ghi chi phí
"""
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.logging_config import setup_logging

# Cấu hình log JSON TRƯỚC khi import các module khác có logger
setup_logging(settings.log_level)

from app import redis_client  # noqa: E402
from app.auth import verify_api_key  # noqa: E402
from app.cost_guard import check_budget, estimate_tokens, record_cost  # noqa: E402
from app.rate_limiter import check_rate_limit  # noqa: E402
from utils.mock_llm import ask as llm_ask  # noqa: E402

logger = logging.getLogger(__name__)

VERSION = "1.0.0"
START_TIME = time.time()
_state = {"ready": False}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──
    settings.validate()          # fail fast: thiếu AGENT_API_KEY ở staging/production → không khởi động
    _state["ready"] = True       # không ping Redis ở đây: Redis chưa lên thì app vẫn chạy, /ready báo 503
    logger.info("startup", extra={"version": VERSION, "environment": settings.environment,
                                  "port": settings.port, "rate_limit_per_minute": settings.rate_limit_per_minute,
                                  "daily_budget_usd": settings.daily_budget_usd,
                                  "monthly_budget_usd": settings.monthly_budget_usd})
    yield
    # ── Graceful shutdown ──
    # uvicorn nhận SIGTERM → ngừng nhận kết nối mới → chờ request đang chạy xong → rồi mới tới đây.
    _state["ready"] = False
    redis_client.close()
    logger.info("shutdown", extra={"uptime_seconds": round(time.time() - START_TIME, 1)})


app = FastAPI(title="Production AI Agent", version=VERSION, lifespan=lifespan,
              docs_url=None if settings.environment == "production" else "/docs", redoc_url=None)


@app.middleware("http")
async def access_log(request: Request, call_next):
    """1 dòng log JSON cho mỗi request + header bảo mật + X-Request-ID."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("unhandled_error", extra={"request_id": request_id, "path": request.url.path})
        response = JSONResponse(status_code=500, content={"detail": "Internal server error"})
    ms = round((time.perf_counter() - started) * 1000, 1)
    if request.url.path not in ("/health", "/ready"):   # probe gọi liên tục — không spam log
        logger.info("request", extra={"request_id": request_id, "method": request.method,
                                      "path": request.url.path, "status": response.status_code, "ms": ms})
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(default=None, max_length=128)


@app.get("/")
def root():
    return {"app": "Production AI Agent", "version": VERSION, "environment": settings.environment}


@app.get("/health")
def health():
    """LIVENESS — luôn 200 khi process còn chạy. Không kiểm tra Redis: Redis chết thì restart agent không sửa được."""
    return {"status": "ok", "version": VERSION, "environment": settings.environment,
            "uptime_seconds": round(time.time() - START_TIME, 1)}


@app.get("/ready")
def ready():
    """READINESS — 200 khi nhận được traffic; 503 khi đang tắt hoặc Redis không kết nối được."""
    if not _state["ready"]:
        return JSONResponse(status_code=503, content={"ready": False, "reason": "starting or shutting down"})
    if not redis_client.redis_healthy():
        return JSONResponse(status_code=503, content={"ready": False, "reason": "redis unavailable"})
    return {"ready": True}


@app.post("/ask")
def ask(body: AskRequest, key_id: str = Depends(verify_api_key)):
    # `def` (không phải async def): FastAPI chạy trong threadpool, nên LLM chậm không chặn
    # event loop — /health vẫn trả lời ngay trong lúc đang có request /ask.
    rate = check_rate_limit(key_id)                     # 429
    check_budget()                                      # 402
    answer = llm_ask(body.question)
    input_tokens, output_tokens = estimate_tokens(body.question), estimate_tokens(answer)
    cost = record_cost(input_tokens, output_tokens)
    logger.info("llm_call", extra={"key_id": key_id, "user_id": body.user_id, "q_len": len(body.question),
                                   "input_tokens": input_tokens, "output_tokens": output_tokens,
                                   "cost_usd": cost})
    return {"question": body.question, "answer": answer,
            "usage": {"requests_remaining": rate["remaining"], "cost_usd": cost}}
